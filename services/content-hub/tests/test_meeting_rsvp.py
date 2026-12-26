from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest


@pytest.fixture
def db_session(client):
    from app import database

    db = database._SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _schedule(client, *, title="Planning", scheduled_at=None, duration_minutes=30, attendees=None):
    scheduled_at = scheduled_at or (datetime.now(timezone.utc) + timedelta(days=1))
    response = client.post(
        "/api/meetings/schedule",
        json={
            "title": title,
            "scheduled_at": scheduled_at.isoformat(),
            "duration_minutes": duration_minutes,
            "attendees": attendees or [],
        },
    )
    assert response.status_code == 200
    return response.json()["meeting"]


def _token_for(db_session, *, meeting_id: str, email: str) -> str:
    from app.database import MeetingAttendee

    attendee = (
        db_session.query(MeetingAttendee)
        .filter(MeetingAttendee.meeting_id == meeting_id, MeetingAttendee.email == email)
        .one()
    )
    return attendee.response_token


def test_schedule_sends_rsvp_email_to_each_attendee(auth_client):
    with patch("app.meeting_service.send_plain_email", return_value=True) as send_email:
        meeting = _schedule(auth_client, title="Kickoff", attendees=["anna@example.com", "ben@example.com"])

    assert send_email.call_count == 2
    recipients = {call.kwargs["to_email"] for call in send_email.call_args_list}
    assert recipients == {"anna@example.com", "ben@example.com"}
    for call in send_email.call_args_list:
        assert "/meetings/rsvp/" in call.kwargs["body"]
    assert meeting["attendees"] == [
        {"email": "anna@example.com", "status": "pending"},
        {"email": "ben@example.com", "status": "pending"},
    ]


def test_update_meeting_sends_rsvp_email_only_to_newly_added_attendee(auth_client):
    with patch("app.meeting_service.send_plain_email", return_value=True):
        meeting = _schedule(auth_client, title="Original", attendees=["anna@example.com"])

    with patch("app.meeting_service.send_plain_email", return_value=True) as send_email:
        response = auth_client.patch(
            f"/api/meetings/{meeting['id']}",
            json={"attendees": ["anna@example.com", "ben@example.com"]},
        )
    assert response.status_code == 200
    assert send_email.call_count == 1
    assert send_email.call_args_list[0].kwargs["to_email"] == "ben@example.com"


def test_rsvp_info_via_public_endpoint(client, auth_client, db_session):
    with patch("app.meeting_service.send_plain_email", return_value=True):
        meeting = _schedule(auth_client, title="Design Review", attendees=["anna@example.com"])
    token = _token_for(db_session, meeting_id=meeting["id"], email="anna@example.com")

    response = client.get(f"/api/meetings/rsvp/{token}")
    assert response.status_code == 200
    payload = response.json()
    assert payload["title"] == "Design Review"
    assert payload["your_status"] == "pending"
    assert payload["meeting_status"] == "scheduled"


def test_rsvp_info_404_for_unknown_token(client):
    response = client.get("/api/meetings/rsvp/does-not-exist")
    assert response.status_code == 404


def test_rsvp_respond_updates_status_without_auth(client, auth_client, db_session):
    with patch("app.meeting_service.send_plain_email", return_value=True):
        meeting = _schedule(auth_client, title="Sync", attendees=["anna@example.com"])
    token = _token_for(db_session, meeting_id=meeting["id"], email="anna@example.com")

    response = client.post(f"/api/meetings/rsvp/{token}", json={"status": "accepted"})
    assert response.status_code == 200
    assert response.json()["your_status"] == "accepted"

    follow_up = client.get(f"/api/meetings/rsvp/{token}")
    assert follow_up.json()["your_status"] == "accepted"


def test_rsvp_respond_rejects_invalid_status(client, auth_client, db_session):
    with patch("app.meeting_service.send_plain_email", return_value=True):
        meeting = _schedule(auth_client, title="Sync", attendees=["anna@example.com"])
    token = _token_for(db_session, meeting_id=meeting["id"], email="anna@example.com")

    response = client.post(f"/api/meetings/rsvp/{token}", json={"status": "maybe"})
    assert response.status_code == 422


def test_rsvp_respond_404_for_unknown_token(client):
    response = client.post("/api/meetings/rsvp/does-not-exist", json={"status": "accepted"})
    assert response.status_code == 404


def test_rsvp_token_only_affects_own_attendee(auth_client, db_session):
    with patch("app.meeting_service.send_plain_email", return_value=True):
        meeting = _schedule(auth_client, title="Standup", attendees=["anna@example.com", "ben@example.com"])
    anna_token = _token_for(db_session, meeting_id=meeting["id"], email="anna@example.com")

    response = auth_client.post(f"/api/meetings/rsvp/{anna_token}", json={"status": "declined"})
    assert response.status_code == 200

    upcoming = auth_client.get("/api/meetings/upcoming")
    row = next(m for m in upcoming.json()["meetings"] if m["id"] == meeting["id"])
    statuses = {attendee["email"]: attendee["status"] for attendee in row["attendees"]}
    assert statuses == {"anna@example.com": "declined", "ben@example.com": "pending"}


def test_each_attendee_gets_a_distinct_unguessable_token(auth_client, db_session):
    with patch("app.meeting_service.send_plain_email", return_value=True):
        meeting = _schedule(auth_client, title="Kickoff", attendees=["anna@example.com", "ben@example.com"])

    anna_token = _token_for(db_session, meeting_id=meeting["id"], email="anna@example.com")
    ben_token = _token_for(db_session, meeting_id=meeting["id"], email="ben@example.com")
    assert anna_token != ben_token
    assert len(anna_token) > 20
