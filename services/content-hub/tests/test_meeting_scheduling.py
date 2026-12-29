from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from fastapi import HTTPException

from app.meeting_service import (
    MAX_RECURRENCE_OCCURRENCES,
    build_ics,
    cancel_meeting,
    count_occurrences_until,
    create_meeting,
    find_overlapping_meetings,
    generate_occurrence_datetimes,
    get_meeting,
    list_meeting_history,
    list_recent_meetings,
    list_upcoming_meetings,
    parse_attendee_emails,
    resolve_recurrence_count,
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

    assert meeting["attendees"] == [
        {"email": "anna@example.com", "status": "pending"},
        {"email": "ben@example.com", "status": "pending"},
    ]
    assert meeting["description"] == "Project kickoff"
    assert meeting["timezone"] == "Europe/Berlin"
    assert meeting["status"] == "scheduled"

    row = get_meeting(db_session, meeting_id=meeting["id"])
    assert sorted(a.email for a in row.attendees) == ["anna@example.com", "ben@example.com"]
    assert all(a.response_token for a in row.attendees)
    assert len({a.response_token for a in row.attendees}) == 2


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


# --- generate_occurrence_datetimes -------------------------------------------


def test_generate_occurrence_datetimes_daily():
    start = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    occurrences = generate_occurrence_datetimes(start, timezone_name="UTC", freq="daily", count=4)
    assert occurrences == [start + timedelta(days=i) for i in range(4)]


def test_generate_occurrence_datetimes_weekly():
    start = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    occurrences = generate_occurrence_datetimes(start, timezone_name="UTC", freq="weekly", count=3)
    assert occurrences == [start + timedelta(weeks=i) for i in range(3)]


def test_generate_occurrence_datetimes_biweekly():
    start = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    occurrences = generate_occurrence_datetimes(start, timezone_name="UTC", freq="biweekly", count=3)
    assert occurrences == [start + timedelta(weeks=2 * i) for i in range(3)]


def test_generate_occurrence_datetimes_monthly():
    start = datetime(2026, 1, 31, 9, 0, tzinfo=timezone.utc)
    occurrences = generate_occurrence_datetimes(start, timezone_name="UTC", freq="monthly", count=4)
    # Jan 31 -> Feb (only 28 days in 2026) -> Mar 31 -> Apr 30 (clamped, not overflowed into May)
    assert [o.month for o in occurrences] == [1, 2, 3, 4]
    assert [o.day for o in occurrences] == [31, 28, 31, 30]


def test_generate_occurrence_datetimes_first_occurrence_is_scheduled_at():
    start = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    occurrences = generate_occurrence_datetimes(start, timezone_name="UTC", freq="daily", count=1)
    assert occurrences == [start]


def test_generate_occurrence_datetimes_preserves_wall_clock_across_dst():
    """A weekly 09:00 Europe/Berlin series spanning the March 2026 DST
    transition (clocks go forward on 2026-03-29) must stay at 09:00 local
    time every week - not drift by an hour in UTC terms, which is what a
    naive "always add exactly 7*24h in UTC" implementation would do."""
    start_local = datetime(2026, 3, 22, 9, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    start_utc = start_local.astimezone(timezone.utc)

    occurrences = generate_occurrence_datetimes(start_utc, timezone_name="Europe/Berlin", freq="weekly", count=3)

    # Before the transition: CET = UTC+1, so 09:00 local is 08:00 UTC.
    assert occurrences[0].astimezone(ZoneInfo("Europe/Berlin")).strftime("%H:%M") == "09:00"
    assert occurrences[0].hour == 8
    # After the transition (2026-03-29 onward): CEST = UTC+2, so 09:00 local
    # is 07:00 UTC - the gap to the previous occurrence is 6 days 23 hours,
    # not a flat 7*24h, which is exactly the DST-safety this is testing.
    assert occurrences[1].astimezone(ZoneInfo("Europe/Berlin")).strftime("%H:%M") == "09:00"
    assert occurrences[1].hour == 7
    assert occurrences[1] - occurrences[0] == timedelta(days=6, hours=23)

    assert occurrences[2].astimezone(ZoneInfo("Europe/Berlin")).strftime("%H:%M") == "09:00"
    assert occurrences[2].hour == 7
    assert occurrences[2] - occurrences[1] == timedelta(days=7)


# --- count_occurrences_until / resolve_recurrence_count ----------------------


def test_count_occurrences_until_boundary_exactly_at_cap():
    start = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    # 52 weekly occurrences span from week 0 to week 51 inclusive.
    until = (start + timedelta(weeks=MAX_RECURRENCE_OCCURRENCES - 1)).date()
    count = count_occurrences_until(start, timezone_name="UTC", freq="weekly", until=until)
    assert count == MAX_RECURRENCE_OCCURRENCES


def test_count_occurrences_until_over_the_cap():
    start = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    until = (start + timedelta(weeks=MAX_RECURRENCE_OCCURRENCES)).date()
    count = count_occurrences_until(start, timezone_name="UTC", freq="weekly", until=until)
    assert count > MAX_RECURRENCE_OCCURRENCES


def test_resolve_recurrence_count_prefers_explicit_count():
    start = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    count = resolve_recurrence_count(start, timezone_name="UTC", freq="daily", count=5, until=None)
    assert count == 5


def test_resolve_recurrence_count_derives_from_until():
    start = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    until = (start + timedelta(days=3)).date()
    count = resolve_recurrence_count(start, timezone_name="UTC", freq="daily", count=None, until=until)
    assert count == 4


# --- schedule_meeting recurrence fields ---------------------------------------


def test_schedule_meeting_standalone_has_null_recurrence_fields(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(db_session, user=user, title="Standalone", scheduled_at=future, duration_minutes=30)
    assert meeting["recurrence_id"] is None
    assert meeting["recurrence_rule"] is None
    assert meeting["recurrence_index"] is None


def test_schedule_meeting_persists_recurrence_fields(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(
        db_session,
        user=user,
        title="Series",
        scheduled_at=future,
        duration_minutes=30,
        recurrence_id="series-123",
        recurrence_rule="WEEKLY",
        recurrence_index=2,
    )
    assert meeting["recurrence_id"] == "series-123"
    assert meeting["recurrence_rule"] == "WEEKLY"
    assert meeting["recurrence_index"] == 2


# --- update_meeting / cancel_meeting scope="following" -----------------------


def _schedule_series(db_session, *, user, start, freq_rule="WEEKLY", count=3, attendee_emails=None):
    """Schedules `count` occurrences one week apart sharing a recurrence_id,
    mirroring what routes.meetings._schedule_recurring_meetings does."""
    recurrence_id = "series-" + start.isoformat()
    meetings = []
    for index in range(count):
        meeting = schedule_meeting(
            db_session,
            user=user,
            title=f"Occurrence {index}",
            scheduled_at=start + timedelta(weeks=index),
            duration_minutes=30,
            attendee_emails=attendee_emails,
            recurrence_id=recurrence_id,
            recurrence_rule=freq_rule,
            recurrence_index=index,
        )
        meetings.append(meeting)
    return meetings


def test_update_meeting_scope_this_only_affects_target(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1)
    series = _schedule_series(db_session, user=user, start=start)

    update_meeting(db_session, meeting_id=series[1]["id"], title="Renamed", scope="this")

    refreshed = [get_meeting(db_session, meeting_id=m["id"]) for m in series]
    assert refreshed[0].title == "Occurrence 0"
    assert refreshed[1].title == "Renamed"
    assert refreshed[2].title == "Occurrence 2"


def test_update_meeting_scope_following_affects_itself_and_future_only(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1)
    series = _schedule_series(db_session, user=user, start=start)

    result = update_meeting(db_session, meeting_id=series[1]["id"], title="Renamed", scope="following")

    refreshed = [get_meeting(db_session, meeting_id=m["id"]) for m in series]
    assert refreshed[0].title == "Occurrence 0"
    assert refreshed[1].title == "Renamed"
    assert refreshed[2].title == "Renamed"
    assert {instance["meeting"]["id"] for instance in result["instances"]} == {series[1]["id"], series[2]["id"]}


def test_update_meeting_scope_following_never_touches_past_instance_even_with_higher_index(db_session):
    """Defends the literal rule from the spec: a past instance must never be
    touched by scope="following", even in the (shouldn't-normally-happen)
    case where its recurrence_index is >= the target's."""
    user = {"db_id": "user-1", "name": "Mike"}
    target_start = datetime.now(timezone.utc) + timedelta(days=1)
    recurrence_id = "weird-series"
    target = schedule_meeting(
        db_session, user=user, title="Target", scheduled_at=target_start, duration_minutes=30,
        recurrence_id=recurrence_id, recurrence_rule="WEEKLY", recurrence_index=2,
    )
    past_but_higher_index = schedule_meeting(
        db_session, user=user, title="Past", scheduled_at=datetime.now(timezone.utc) - timedelta(days=1),
        duration_minutes=30, recurrence_id=recurrence_id, recurrence_rule="WEEKLY", recurrence_index=5,
    )

    update_meeting(db_session, meeting_id=target["id"], title="Renamed", scope="following")

    past_row = get_meeting(db_session, meeting_id=past_but_higher_index["id"])
    assert past_row.title == "Past"


def test_update_meeting_scope_following_shifts_scheduled_at_by_delta_not_collapse(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1)
    series = _schedule_series(db_session, user=user, start=start)

    new_time_for_second = series[1]["scheduled_at"]
    new_time_for_second = datetime.fromisoformat(new_time_for_second) + timedelta(hours=2)
    update_meeting(db_session, meeting_id=series[1]["id"], scheduled_at=new_time_for_second, scope="following")

    def _utc(value: datetime) -> datetime:
        # SQLite doesn't round-trip tzinfo, same caveat as meeting_service._as_utc.
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)

    refreshed = [get_meeting(db_session, meeting_id=m["id"]) for m in series]
    assert _utc(refreshed[0].scheduled_at) == datetime.fromisoformat(series[0]["scheduled_at"])
    assert _utc(refreshed[1].scheduled_at) == new_time_for_second
    expected_third = datetime.fromisoformat(series[2]["scheduled_at"]) + timedelta(hours=2)
    assert _utc(refreshed[2].scheduled_at) == expected_third


def test_update_meeting_scope_following_is_noop_for_standalone_meeting(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(db_session, user=user, title="Standalone", scheduled_at=future, duration_minutes=30)

    result = update_meeting(db_session, meeting_id=meeting["id"], title="Renamed", scope="following")

    assert result["meeting"]["title"] == "Renamed"
    assert len(result["instances"]) == 1


def test_cancel_meeting_scope_this_only_cancels_target(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1)
    series = _schedule_series(db_session, user=user, start=start)

    cancel_meeting(db_session, meeting_id=series[1]["id"], scope="this")

    refreshed = [get_meeting(db_session, meeting_id=m["id"]) for m in series]
    assert refreshed[0].status == "scheduled"
    assert refreshed[1].status == "cancelled"
    assert refreshed[2].status == "scheduled"


def test_cancel_meeting_scope_following_cancels_itself_and_future_only(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1)
    series = _schedule_series(db_session, user=user, start=start)

    result = cancel_meeting(db_session, meeting_id=series[1]["id"], scope="following")

    refreshed = [get_meeting(db_session, meeting_id=m["id"]) for m in series]
    assert refreshed[0].status == "scheduled"
    assert refreshed[1].status == "cancelled"
    assert refreshed[2].status == "cancelled"
    assert {instance["meeting"]["id"] for instance in result["instances"]} == {series[1]["id"], series[2]["id"]}


def test_cancel_meeting_scope_following_never_touches_other_series(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    start = datetime.now(timezone.utc) + timedelta(days=1)
    series_a = _schedule_series(db_session, user=user, start=start)
    series_b = _schedule_series(db_session, user=user, start=start + timedelta(hours=5))

    cancel_meeting(db_session, meeting_id=series_a[0]["id"], scope="following")

    for meeting in series_b:
        row = get_meeting(db_session, meeting_id=meeting["id"])
        assert row.status == "scheduled"


def test_cancel_meeting_scope_following_is_noop_for_standalone_meeting(db_session):
    user = {"db_id": "user-1", "name": "Mike"}
    future = datetime.now(timezone.utc) + timedelta(days=1)
    meeting = schedule_meeting(db_session, user=user, title="Standalone", scheduled_at=future, duration_minutes=30)

    result = cancel_meeting(db_session, meeting_id=meeting["id"], scope="following")

    assert result["meeting"]["status"] == "cancelled"
    assert len(result["instances"]) == 1


# --- schemas.py recurrence validation -----------------------------------------


def test_recurrence_spec_rejects_both_until_and_count():
    from pydantic import ValidationError

    from app.schemas import RecurrenceSpec

    with pytest.raises(ValidationError):
        RecurrenceSpec(freq="weekly", until=date(2026, 12, 31), count=5)


def test_recurrence_spec_rejects_neither_until_nor_count():
    from pydantic import ValidationError

    from app.schemas import RecurrenceSpec

    with pytest.raises(ValidationError):
        RecurrenceSpec(freq="weekly")


def test_recurrence_spec_accepts_count_only():
    from app.schemas import RecurrenceSpec

    spec = RecurrenceSpec(freq="weekly", count=10)
    assert spec.count == 10


def test_recurrence_spec_accepts_until_only():
    from app.schemas import RecurrenceSpec

    spec = RecurrenceSpec(freq="weekly", until=date(2026, 12, 31))
    assert spec.until == date(2026, 12, 31)


def test_recurrence_spec_rejects_count_over_52():
    from pydantic import ValidationError

    from app.schemas import RecurrenceSpec

    with pytest.raises(ValidationError):
        RecurrenceSpec(freq="daily", count=53)


def test_meeting_schedule_request_rejects_until_implying_too_many_occurrences():
    from pydantic import ValidationError

    from app.schemas import MeetingScheduleRequest

    start = datetime.now(timezone.utc) + timedelta(days=1)
    with pytest.raises(ValidationError):
        MeetingScheduleRequest(
            scheduled_at=start,
            timezone="UTC",
            recurrence={"freq": "daily", "until": (start + timedelta(days=200)).date()},
        )


def test_meeting_schedule_request_accepts_until_at_the_cap():
    from app.schemas import MeetingScheduleRequest

    start = datetime.now(timezone.utc) + timedelta(days=1)
    until = (start + timedelta(weeks=MAX_RECURRENCE_OCCURRENCES - 1)).date()
    request = MeetingScheduleRequest(
        scheduled_at=start,
        timezone="UTC",
        recurrence={"freq": "weekly", "until": until},
    )
    assert request.recurrence.until == until


def test_meeting_schedule_request_accepts_recurring_payload_with_count():
    from app.schemas import MeetingScheduleRequest

    start = datetime.now(timezone.utc) + timedelta(days=1)
    request = MeetingScheduleRequest(
        scheduled_at=start,
        timezone="UTC",
        recurrence={"freq": "monthly", "count": 6},
    )
    assert request.recurrence.freq == "monthly"
    assert request.recurrence.count == 6


def test_meeting_schedule_request_defaults_recurrence_to_none():
    from app.schemas import MeetingScheduleRequest

    start = datetime.now(timezone.utc) + timedelta(days=1)
    request = MeetingScheduleRequest(scheduled_at=start)
    assert request.recurrence is None


def test_meeting_update_request_defaults_scope_to_this():
    from app.schemas import MeetingUpdateRequest

    request = MeetingUpdateRequest()
    assert request.scope == "this"
