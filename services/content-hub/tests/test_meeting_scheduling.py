from datetime import datetime, timedelta, timezone

import pytest

from fastapi import HTTPException

from app.meeting_service import (
    build_ics,
    cancel_meeting,
    create_meeting,
    find_overlapping_meetings,
    get_meeting,
    list_meeting_history,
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


# --- list_meeting_history ----------------------------------------------------


def test_history_includes_past_meeting_and_excludes_future(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    past = datetime.now(timezone.utc) - timedelta(hours=3)
    future = datetime.now(timezone.utc) + timedelta(days=1)
    past_meeting = schedule_meeting(db_session, user=user, title="Old one", scheduled_at=past, duration_minutes=30)
    future_meeting = schedule_meeting(db_session, user=user, title="Future one", scheduled_at=future, duration_minutes=30)

    history = list_meeting_history(db_session)
    ids = [m["id"] for m in history]
    assert past_meeting["id"] in ids
    assert future_meeting["id"] not in ids


def test_history_includes_cancelled_meeting_even_if_in_the_future(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=2)
    meeting = schedule_meeting(db_session, user=user, title="Cancelled future", scheduled_at=future, duration_minutes=30)
    cancel_meeting(db_session, meeting_id=meeting["id"])

    history = list_meeting_history(db_session)
    assert any(m["id"] == meeting["id"] for m in history)


def test_history_excludes_instant_meetings(db_session):
    """Instant/ad-hoc calls (no scheduled_at) are never cancellable and
    never "past" in the scheduled sense, so they should never show up in
    history, no matter how old."""
    user = {"db_id": "user-1", "name": "Mike"}
    meeting = create_meeting(db_session, user=user, title="Quick sync")

    history = list_meeting_history(db_session)
    assert not any(m["id"] == meeting["id"] for m in history)


def test_history_orders_most_recent_first(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    older = datetime.now(timezone.utc) - timedelta(days=5)
    newer = datetime.now(timezone.utc) - timedelta(hours=1)
    older_meeting = schedule_meeting(db_session, user=user, title="Older", scheduled_at=older, duration_minutes=30)
    newer_meeting = schedule_meeting(db_session, user=user, title="Newer", scheduled_at=newer, duration_minutes=30)

    history = list_meeting_history(db_session)
    ids = [m["id"] for m in history]
    assert ids.index(newer_meeting["id"]) < ids.index(older_meeting["id"])


def test_history_search_filters_by_title(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    match = schedule_meeting(db_session, user=user, title="Quarterly Planning", scheduled_at=past, duration_minutes=30)
    other = schedule_meeting(db_session, user=user, title="Standup", scheduled_at=past, duration_minutes=30)

    history = list_meeting_history(db_session, search="planning")
    ids = [m["id"] for m in history]
    assert match["id"] in ids
    assert other["id"] not in ids


def test_history_attendee_filter_matches_joined_table(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    match = schedule_meeting(
        db_session,
        user=user,
        title="With Anna",
        scheduled_at=past,
        duration_minutes=30,
        attendee_emails=["anna@example.com"],
    )
    other = schedule_meeting(
        db_session,
        user=user,
        title="Without Anna",
        scheduled_at=past,
        duration_minutes=30,
        attendee_emails=["ben@example.com"],
    )

    history = list_meeting_history(db_session, attendee="anna")
    ids = [m["id"] for m in history]
    assert match["id"] in ids
    assert other["id"] not in ids


def test_history_date_range_filter(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    in_range = datetime.now(timezone.utc) - timedelta(days=2)
    out_of_range = datetime.now(timezone.utc) - timedelta(days=20)
    in_range_meeting = schedule_meeting(db_session, user=user, title="In range", scheduled_at=in_range, duration_minutes=30)
    out_of_range_meeting = schedule_meeting(
        db_session, user=user, title="Out of range", scheduled_at=out_of_range, duration_minutes=30
    )

    history = list_meeting_history(
        db_session,
        date_from=datetime.now(timezone.utc) - timedelta(days=5),
        date_to=datetime.now(timezone.utc),
    )
    ids = [m["id"] for m in history]
    assert in_range_meeting["id"] in ids
    assert out_of_range_meeting["id"] not in ids


def test_history_status_filter_scheduled_excludes_cancelled(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    future = datetime.now(timezone.utc) + timedelta(days=1)
    kept = schedule_meeting(db_session, user=user, title="Still scheduled", scheduled_at=past, duration_minutes=30)
    # Cancelled while still in the future (cancel_meeting rejects a meeting
    # that has already started) - it still belongs in history because it's
    # cancelled, regardless of when it was scheduled for.
    cancelled = schedule_meeting(db_session, user=user, title="Was cancelled", scheduled_at=future, duration_minutes=30)
    cancel_meeting(db_session, meeting_id=cancelled["id"])

    history = list_meeting_history(db_session, status="scheduled")
    ids = [m["id"] for m in history]
    assert kept["id"] in ids
    assert cancelled["id"] not in ids

    only_cancelled = list_meeting_history(db_session, status="cancelled")
    cancelled_ids = [m["id"] for m in only_cancelled]
    assert cancelled["id"] in cancelled_ids
    assert kept["id"] not in cancelled_ids


def test_history_pagination_limit_and_offset(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    base = datetime.now(timezone.utc) - timedelta(hours=1)
    meetings = [
        schedule_meeting(
            db_session,
            user=user,
            title=f"Past {i}",
            scheduled_at=base - timedelta(minutes=i),
            duration_minutes=30,
        )
        for i in range(5)
    ]
    # most-recent-first => meetings[0] ("Past 0") sorts first, meetings[4] last.
    expected_order = [m["id"] for m in meetings]

    page1 = list_meeting_history(db_session, limit=2, offset=0)
    page2 = list_meeting_history(db_session, limit=2, offset=2)
    assert [m["id"] for m in page1] == expected_order[0:2]
    assert [m["id"] for m in page2] == expected_order[2:4]


# --- search/attendee/date filters on the existing list endpoints ------------


def test_upcoming_search_filter(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    match = schedule_meeting(db_session, user=user, title="Budget Review", scheduled_at=future, duration_minutes=30)
    other = schedule_meeting(db_session, user=user, title="Standup", scheduled_at=future, duration_minutes=30)

    upcoming = list_upcoming_meetings(db_session, search="budget")
    ids = [m["id"] for m in upcoming]
    assert match["id"] in ids
    assert other["id"] not in ids


def test_upcoming_attendee_filter(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    match = schedule_meeting(
        db_session,
        user=user,
        title="With carl",
        scheduled_at=future,
        duration_minutes=30,
        attendee_emails=["carl@example.com"],
    )
    other = schedule_meeting(db_session, user=user, title="No attendees", scheduled_at=future, duration_minutes=30)

    upcoming = list_upcoming_meetings(db_session, attendee="carl")
    ids = [m["id"] for m in upcoming]
    assert match["id"] in ids
    assert other["id"] not in ids


def test_recent_date_range_filter(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    now = datetime.now(timezone.utc)
    in_range = schedule_meeting(db_session, user=user, title="In range", scheduled_at=now - timedelta(minutes=10), duration_minutes=30)

    recent = list_recent_meetings(
        db_session,
        date_from=now - timedelta(hours=1),
        date_to=now + timedelta(hours=1),
    )
    ids = [m["id"] for m in recent]
    assert in_range["id"] in ids


# --- find_overlapping_meetings ------------------------------------------------


def test_find_overlapping_meetings_detects_true_overlap(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=2)
    existing = schedule_meeting(db_session, user=user, title="Existing", scheduled_at=start, duration_minutes=60)

    overlap_start = start + timedelta(minutes=30)
    conflicts = find_overlapping_meetings(
        db_session, user_id="user-1", scheduled_at=overlap_start, duration_minutes=30
    )
    assert any(c["id"] == existing["id"] for c in conflicts)


def test_find_overlapping_meetings_true_negative_for_adjacent_times(db_session):
    """Back-to-back meetings (one ends exactly when the other starts) must
    not be flagged as overlapping - [start, end) is half-open."""
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=2)
    schedule_meeting(db_session, user=user, title="First", scheduled_at=start, duration_minutes=30)

    adjacent_start = start + timedelta(minutes=30)
    conflicts = find_overlapping_meetings(
        db_session, user_id="user-1", scheduled_at=adjacent_start, duration_minutes=30
    )
    assert conflicts == []


def test_find_overlapping_meetings_true_negative_for_other_user(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    other_user = {"db_id": "user-2", "name": "Anna"}
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=2)
    schedule_meeting(db_session, user=user, title="Mike's meeting", scheduled_at=start, duration_minutes=60)

    conflicts = find_overlapping_meetings(
        db_session, user_id="user-2", scheduled_at=start, duration_minutes=60
    )
    assert conflicts == []
    _ = other_user  # not otherwise needed; documents intent


def test_find_overlapping_meetings_excludes_meeting_being_edited(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=2)
    meeting = schedule_meeting(db_session, user=user, title="Self", scheduled_at=start, duration_minutes=60)

    conflicts = find_overlapping_meetings(
        db_session,
        user_id="user-1",
        scheduled_at=start,
        duration_minutes=60,
        exclude_meeting_id=meeting["id"],
    )
    assert conflicts == []


def test_find_overlapping_meetings_ignores_cancelled_meetings(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=2)
    meeting = schedule_meeting(db_session, user=user, title="Cancelled", scheduled_at=start, duration_minutes=60)
    cancel_meeting(db_session, meeting_id=meeting["id"])

    conflicts = find_overlapping_meetings(
        db_session, user_id="user-1", scheduled_at=start, duration_minutes=60
    )
    assert conflicts == []
