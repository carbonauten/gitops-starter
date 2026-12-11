from datetime import datetime, timedelta, timezone

import pytest

from fastapi import HTTPException

from app.meeting_service import (
    build_ics,
    cancel_meeting,
    create_meeting,
    get_meeting,
    list_recent_meetings,
    list_upcoming_meetings,
    parse_attendee_emails,
    schedule_meeting,
    update_meeting,
)


@pytest.fixture
def db_session(client):
    from app import database

    db = database._SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_parse_attendee_emails_filters_invalid_entries():
    raw = "anna@example.com, not-an-email ben@example.com;  , ,carl@example.com"
    assert parse_attendee_emails(raw) == ["anna@example.com", "ben@example.com", "carl@example.com"]


def test_parse_attendee_emails_empty_string():
    assert parse_attendee_emails("") == []


def test_parse_attendee_emails_accepts_list_input():
    raw = ["anna@example.com", "not-an-email", "  ", "ben@example.com"]
    assert parse_attendee_emails(raw) == ["anna@example.com", "ben@example.com"]


def test_parse_attendee_emails_empty_list():
    assert parse_attendee_emails([]) == []


def test_schedule_meeting_appears_in_upcoming_not_recent(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(db_session, user=user, title="Standup", scheduled_at=future, duration_minutes=45)

    assert meeting["scheduled_at"] is not None
    assert meeting["duration_minutes"] == 45
    assert meeting["ics_url"] == f"/api/meetings/{meeting['id']}/ics"

    upcoming = list_upcoming_meetings(db_session)
    assert any(m["id"] == meeting["id"] for m in upcoming)

    recent = list_recent_meetings(db_session)
    assert not any(m["id"] == meeting["id"] for m in recent)


def test_scheduled_meeting_in_the_past_counts_as_recent_not_upcoming(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    just_started = datetime.now(timezone.utc) - timedelta(minutes=5)
    meeting = schedule_meeting(db_session, user=user, title="Live now", scheduled_at=just_started, duration_minutes=30)

    recent = list_recent_meetings(db_session)
    assert any(m["id"] == meeting["id"] for m in recent)

    upcoming = list_upcoming_meetings(db_session)
    assert not any(m["id"] == meeting["id"] for m in upcoming)


def test_long_ended_scheduled_meeting_drops_out_of_recent(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    long_ago = datetime.now(timezone.utc) - timedelta(hours=5)
    meeting = schedule_meeting(db_session, user=user, title="Old", scheduled_at=long_ago, duration_minutes=30)

    recent = list_recent_meetings(db_session)
    assert not any(m["id"] == meeting["id"] for m in recent)


def test_instant_meeting_still_works_unaffected(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    meeting = create_meeting(db_session, user=user, title="Quick sync")
    assert meeting["scheduled_at"] is None
    recent = list_recent_meetings(db_session)
    assert any(m["id"] == meeting["id"] for m in recent)


def test_duration_is_clamped_to_sane_bounds(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    too_short = schedule_meeting(db_session, user=user, title="x", scheduled_at=future, duration_minutes=1)
    assert too_short["duration_minutes"] == 5
    too_long = schedule_meeting(db_session, user=user, title="y", scheduled_at=future, duration_minutes=10000)
    assert too_long["duration_minutes"] == 8 * 60


def test_build_ics_contains_expected_fields(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=2)
    meeting_dict = schedule_meeting(db_session, user=user, title="Planning", scheduled_at=future, duration_minutes=60)
    from app.meeting_service import get_meeting

    meeting = get_meeting(db_session, meeting_id=meeting_dict["id"])
    ics = build_ics(meeting, organizer_email="mike@example.com", organizer_name="Mike").decode("utf-8")

    assert "BEGIN:VCALENDAR" in ics
    assert "SUMMARY:Planning" in ics
    assert "ORGANIZER;CN=Mike:mailto:mike@example.com" in ics
    assert meeting.room_name in ics
    assert ics.endswith("END:VCALENDAR\r\n")


# --- attendee persistence ---------------------------------------------------


def test_schedule_meeting_persists_attendees(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(
        db_session,
        user=user,
        title="Kickoff",
        scheduled_at=future,
        duration_minutes=30,
        description="Project kickoff",
        timezone_name="Europe/Berlin",
        attendee_emails=["anna@example.com", "ben@example.com"],
    )

    assert meeting["attendees"] == ["anna@example.com", "ben@example.com"]
    assert meeting["description"] == "Project kickoff"
    assert meeting["timezone"] == "Europe/Berlin"
    assert meeting["status"] == "scheduled"

    row = get_meeting(db_session, meeting_id=meeting["id"])
    assert sorted(a.email for a in row.attendees) == ["anna@example.com", "ben@example.com"]


# --- update_meeting ----------------------------------------------------------


def test_update_meeting_applies_changes_and_diffs_attendees(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(
        db_session,
        user=user,
        title="Kickoff",
        scheduled_at=future,
        duration_minutes=30,
        attendee_emails=["anna@example.com", "ben@example.com"],
    )

    new_time = future + timedelta(hours=2)
    result = update_meeting(
        db_session,
        meeting_id=meeting["id"],
        title="Kickoff v2",
        scheduled_at=new_time,
        duration_minutes=45,
        attendee_emails=["ben@example.com", "carl@example.com"],
    )

    assert result["meeting"]["title"] == "Kickoff v2"
    assert result["meeting"]["duration_minutes"] == 45
    assert sorted(result["attendee_emails"]) == ["ben@example.com", "carl@example.com"]
    assert result["added_attendees"] == ["carl@example.com"]
    assert result["removed_attendees"] == ["anna@example.com"]


def test_update_meeting_fails_once_started(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    meeting = schedule_meeting(db_session, user=user, title="Started", scheduled_at=past, duration_minutes=30)

    with pytest.raises(HTTPException) as exc_info:
        update_meeting(db_session, meeting_id=meeting["id"], title="Too late")
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "meeting_already_started"


def test_update_meeting_fails_when_already_cancelled(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(db_session, user=user, title="Cancel me", scheduled_at=future, duration_minutes=30)
    cancel_meeting(db_session, meeting_id=meeting["id"])

    with pytest.raises(HTTPException) as exc_info:
        update_meeting(db_session, meeting_id=meeting["id"], title="Too late")
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "already_cancelled"


def test_update_meeting_fails_for_instant_meeting(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    meeting = create_meeting(db_session, user=user, title="Instant")

    with pytest.raises(HTTPException) as exc_info:
        update_meeting(db_session, meeting_id=meeting["id"], title="Nope")
    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "not_a_scheduled_meeting"


# --- cancel_meeting -----------------------------------------------------------


def test_cancel_meeting_flips_status_and_disappears_from_lists(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(
        db_session,
        user=user,
        title="To cancel",
        scheduled_at=future,
        duration_minutes=30,
        attendee_emails=["anna@example.com"],
    )

    result = cancel_meeting(db_session, meeting_id=meeting["id"])
    assert result["meeting"]["status"] == "cancelled"
    assert result["attendee_emails"] == ["anna@example.com"]

    upcoming = list_upcoming_meetings(db_session)
    assert not any(m["id"] == meeting["id"] for m in upcoming)

    # the row and its attendees stay in the database (soft delete)
    row = get_meeting(db_session, meeting_id=meeting["id"])
    assert row.status == "cancelled"
    assert len(row.attendees) == 1


def test_cancel_meeting_fails_when_already_cancelled(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(db_session, user=user, title="Twice", scheduled_at=future, duration_minutes=30)
    cancel_meeting(db_session, meeting_id=meeting["id"])

    with pytest.raises(HTTPException) as exc_info:
        cancel_meeting(db_session, meeting_id=meeting["id"])
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "already_cancelled"


# --- attendee list caps (schemas.py) ----------------------------------------


def test_meeting_schedule_request_rejects_too_many_attendees():
    from pydantic import ValidationError

    from app.schemas import MeetingScheduleRequest

    with pytest.raises(ValidationError):
        MeetingScheduleRequest(
            scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
            attendees=[f"person{i}@example.com" for i in range(51)],
        )


def test_meeting_schedule_request_accepts_attendee_list_at_the_cap():
    from app.schemas import MeetingScheduleRequest

    request = MeetingScheduleRequest(
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
        attendees=[f"person{i}@example.com" for i in range(50)],
    )
    assert len(request.attendees) == 50


def test_meeting_schedule_request_rejects_oversized_attendee_email():
    from pydantic import ValidationError

    from app.schemas import MeetingScheduleRequest

    with pytest.raises(ValidationError):
        MeetingScheduleRequest(
            scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
            attendees=["a" * 310 + "@example.com"],  # over the 320-char RFC 5321 cap
        )


def test_meeting_update_request_rejects_too_many_attendees():
    from pydantic import ValidationError

    from app.schemas import MeetingUpdateRequest

    with pytest.raises(ValidationError):
        MeetingUpdateRequest(attendees=[f"person{i}@example.com" for i in range(51)])


def test_cancel_meeting_fails_once_started(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    meeting = schedule_meeting(db_session, user=user, title="Started", scheduled_at=past, duration_minutes=30)

    with pytest.raises(HTTPException) as exc_info:
        cancel_meeting(db_session, meeting_id=meeting["id"])
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "meeting_already_started"
