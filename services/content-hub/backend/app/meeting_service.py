from __future__ import annotations

import calendar
import logging
import re
import secrets
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .config import get_settings
from .database import Meeting, MeetingAttendee, UserAccount
from .email_service import send_plain_email

logger = logging.getLogger(__name__)

# Default lookahead window for find_meetings_needing_reminder, and default
# fallback name used in a reminder email's "from" line when neither the
# Meeting row nor the organizer's UserAccount has one - see
# send_meeting_reminder below.
DEFAULT_REMINDER_WINDOW_MINUTES = 15
DEFAULT_ORGANIZER_NAME = "Organizer"

# meet.jit.si is Jitsi's free, public instance: no server-side auth needed,
# anyone with the room URL can join. Room names live in a global namespace,
# so a distinctive prefix avoids accidentally colliding with a stranger's
# room. Self-hosting Jitsi instead would need its own infrastructure (prosody
# + jicofo + jvb + web) - not done here, see services/README for the
# tradeoff if private hosting becomes a requirement.
JITSI_DOMAIN = "meet.jit.si"
ROOM_PREFIX = "elphen-"
RECENT_WINDOW_HOURS = 12
LIVE_GRACE_MINUTES = 15  # a scheduled call still shows as "live" a bit past its nominal end
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Pagination defaults for the list_* functions below. MAX_LIST_LIMIT caps
# what a caller can request via the `limit` query param so a crafted request
# can't force an unbounded table scan.
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 100

# Recurring meetings are materialized as individual Meeting rows (see
# generate_occurrence_datetimes below) rather than synced to the calendar
# providers as a native recurring event, so an unbounded `until` can't be
# allowed to generate an unbounded number of rows/calendar invites - 52 is a
# year of weekly occurrences, a generous but still finite ceiling.
MAX_RECURRENCE_OCCURRENCES = 52
RecurrenceFreq = Literal["daily", "weekly", "biweekly", "monthly"]
RECURRENCE_FREQ_TO_RULE: dict[str, str] = {
    "daily": "DAILY",
    "weekly": "WEEKLY",
    "biweekly": "BIWEEKLY",
    "monthly": "MONTHLY",
}


def _as_utc(value: datetime) -> datetime:
    """SQLite (used in tests/dev) doesn't round-trip tzinfo through
    DateTime(timezone=True), so a value read back from the DB can come back
    naive even though we stored it as UTC-aware - normalize before any
    comparison/arithmetic against a tz-aware "now"."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _recurrence_zone(timezone_name: str) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(timezone_name)
    except Exception:
        return timezone.utc


def _add_months(value: datetime, months: int) -> datetime:
    """Calendar-month addition, clamping the day-of-month into the target
    month (e.g. Jan 31 + 1 month -> Feb 28/29) instead of overflowing into
    the month after."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _advance_occurrence(first_local: datetime, freq: str, index: int) -> datetime:
    """The `index`-th (0-based) occurrence after `first_local`, expressed in
    `first_local`'s own (aware, zoneinfo-backed) tzinfo. Adding a timedelta
    to a zoneinfo-aware datetime re-resolves the UTC offset lazily from the
    resulting wall-clock fields rather than baking in the offset at the
    moment of the add, so this keeps the same local wall-clock time (e.g.
    9:00 Europe/Berlin) across a DST transition instead of drifting by an
    hour - no manual offset math needed. Calendar-month arithmetic for
    "monthly" is handled separately via _add_months since a month isn't a
    fixed number of days."""
    if freq == "daily":
        return first_local + timedelta(days=index)
    if freq == "weekly":
        return first_local + timedelta(weeks=index)
    if freq == "biweekly":
        return first_local + timedelta(weeks=2 * index)
    if freq == "monthly":
        return _add_months(first_local, index)
    raise ValueError(f"unknown recurrence freq: {freq!r}")


def generate_occurrence_datetimes(
    scheduled_at: datetime,
    *,
    timezone_name: str,
    freq: str,
    count: int,
) -> list[datetime]:
    """Materializes `count` occurrence instants (index 0 is `scheduled_at`
    itself) for a recurring series, advancing in the series' own timezone's
    wall-clock time rather than in fixed UTC deltas - see _advance_occurrence
    for why that matters across DST transitions."""
    tz = _recurrence_zone(timezone_name)
    first_local = _as_utc(scheduled_at).astimezone(tz)
    return [_advance_occurrence(first_local, freq, index).astimezone(timezone.utc) for index in range(max(0, count))]


def count_occurrences_until(
    scheduled_at: datetime,
    *,
    timezone_name: str,
    freq: str,
    until: date,
) -> int:
    """How many occurrences a recurring series starting at `scheduled_at`
    would generate before and including `until` (a calendar date in the
    series' own timezone, inclusive through its last local instant). Stops
    early once it's clear the cap is exceeded, so a bogus far-future `until`
    can't make this loop unboundedly - callers use this only to validate
    against MAX_RECURRENCE_OCCURRENCES, never to materialize the result."""
    tz = _recurrence_zone(timezone_name)
    first_local = _as_utc(scheduled_at).astimezone(tz)
    until_end = datetime.combine(until, dt_time.max, tzinfo=tz)

    count = 0
    while count <= MAX_RECURRENCE_OCCURRENCES + 1:
        if _advance_occurrence(first_local, freq, count) > until_end:
            break
        count += 1
    return count


def resolve_recurrence_count(
    scheduled_at: datetime,
    *,
    timezone_name: str,
    freq: str,
    count: int | None,
    until: date | None,
) -> int:
    """Shared by the schema validator (which only knows `until`/`count` as
    entered) and the scheduling route (which needs the concrete number of
    occurrences to generate): `count` wins when given directly, otherwise
    it's derived from `until`."""
    if count is not None:
        return count
    if until is not None:
        return count_occurrences_until(scheduled_at, timezone_name=timezone_name, freq=freq, until=until)
    return 1


def _clamp_limit(limit: int) -> int:
    # Callers (the routes) request limit+1 internally to detect "has_more"
    # without a separate COUNT query, so the ceiling here is MAX_LIST_LIMIT+1
    # - the public `limit` query param itself is still capped at
    # MAX_LIST_LIMIT via its own Query(le=MAX_LIST_LIMIT) validation.
    return max(1, min(int(limit or DEFAULT_LIST_LIMIT), MAX_LIST_LIMIT + 1))


def _escape_like(value: str) -> str:
    """Escapes LIKE/ILIKE wildcard characters in free-text search input so a
    literal "%" or "_" in a title/email is matched literally instead of
    acting as a wildcard. The value itself is still passed as a bound
    parameter (never interpolated into SQL text), so this is a correctness
    fix, not a SQL-injection concern."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _apply_status_filter(stmt, status: str):
    """`status` is one of "scheduled" | "cancelled" | "all" - any other
    value is treated as "scheduled" (the pre-existing default behaviour of
    excluding cancelled meetings)."""
    if status == "all":
        return stmt
    if status == "cancelled":
        return stmt.where(Meeting.status == "cancelled")
    return stmt.where(Meeting.status == "scheduled")


def _apply_text_filters(
    stmt,
    *,
    search: str | None = None,
    attendee: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    """Shared search/filter params for all list_* functions below. `attendee`
    uses a correlated EXISTS (via the ORM relationship's `.any()`) rather
    than a JOIN, so it can't multiply result rows and break pagination."""
    if search and search.strip():
        stmt = stmt.where(Meeting.title.ilike(f"%{_escape_like(search.strip())}%", escape="\\"))
    if attendee and attendee.strip():
        needle = f"%{_escape_like(attendee.strip())}%"
        stmt = stmt.where(Meeting.attendees.any(MeetingAttendee.email.ilike(needle, escape="\\")))
    if date_from is not None:
        stmt = stmt.where(Meeting.scheduled_at >= _as_utc(date_from))
    if date_to is not None:
        stmt = stmt.where(Meeting.scheduled_at <= _as_utc(date_to))
    return stmt


def _new_room_name() -> str:
    return f"{ROOM_PREFIX}{secrets.token_hex(5)}"


def meeting_url(room_name: str) -> str:
    return f"https://{JITSI_DOMAIN}/{room_name}"


def _new_response_token() -> str:
    return secrets.token_urlsafe(32)


def _serialize(meeting: Meeting) -> dict[str, Any]:
    return {
        "id": meeting.id,
        "room_name": meeting.room_name,
        "title": meeting.title,
        "description": meeting.description or "",
        "agenda": meeting.agenda or "",
        "notes": meeting.notes or "",
        "status": meeting.status or "scheduled",
        "created_by_id": meeting.created_by_id,
        "created_by_name": meeting.created_by_name,
        "created_at": _as_utc(meeting.created_at).isoformat() if meeting.created_at else None,
        "scheduled_at": _as_utc(meeting.scheduled_at).isoformat() if meeting.scheduled_at else None,
        "duration_minutes": meeting.duration_minutes,
        "timezone": meeting.timezone or "UTC",
        # Status, not response_token: the token is only ever handed out via
        # the RSVP email itself (see send_meeting_rsvp_email), never echoed
        # back through this serialization, which any logged-in user with
        # access to the meeting can see.
        "attendees": [
            {"email": attendee.email, "status": attendee.status or "pending"}
            for attendee in sorted((meeting.attendees or []), key=lambda attendee: attendee.email)
        ],
        "url": meeting_url(meeting.room_name),
        "domain": JITSI_DOMAIN,
        "ics_url": f"/api/meetings/{meeting.id}/ics",
        # NULL on a standalone meeting - a non-null recurrence_id tells the
        # frontend this meeting belongs to a series, so it can offer the
        # "this" vs "this and following" choice on edit/cancel.
        "recurrence_id": meeting.recurrence_id,
        "recurrence_rule": meeting.recurrence_rule,
        "recurrence_index": meeting.recurrence_index,
    }


def create_meeting(db: Session, *, user: dict[str, Any], title: str = "") -> dict[str, Any]:
    meeting = Meeting(
        room_name=_new_room_name(),
        title=(title or "").strip()[:300],
        created_by_id=str(user.get("db_id") or user.get("id") or ""),
        created_by_name=str(user.get("name") or "User"),
        status="scheduled",
    )
    db.add(meeting)
    db.commit()
    db.refresh(meeting)
    return _serialize(meeting)


def parse_attendee_emails(raw: str | list[str]) -> list[str]:
    """Accepts either the legacy free-text form (comma/semicolon/space
    separated) or a list of strings (the current MeetingScheduleRequest
    shape) and returns the subset that look like valid email addresses,
    silently dropping anything else - same lenient behaviour either way."""
    if isinstance(raw, list):
        candidates = [str(item).strip() for item in raw]
    else:
        candidates = re.split(r"[,;\s]+", (raw or "").strip())
    return [email for email in candidates if email and EMAIL_RE.match(email)]


def schedule_meeting(
    db: Session,
    *,
    user: dict[str, Any],
    title: str,
    scheduled_at: datetime,
    duration_minutes: int = 30,
    description: str = "",
    agenda: str = "",
    timezone_name: str = "UTC",
    attendee_emails: list[str] | None = None,
    recurrence_id: str | None = None,
    recurrence_rule: str | None = None,
    recurrence_index: int | None = None,
) -> dict[str, Any]:
    """Schedules one meeting. For a recurring series, the caller (the
    /schedule route) generates each occurrence's `scheduled_at` up front via
    generate_occurrence_datetimes and calls this once per occurrence, passing
    the same `recurrence_id` (a fresh UUID shared by the whole series) and an
    incrementing `recurrence_index` - each occurrence is otherwise an
    entirely ordinary meeting, with its own Outlook event / mailbox.org
    invite created by the exact same per-meeting flow as a standalone
    meeting (see routes/meetings.py's _sync_calendar_for_schedule)."""
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    duration = max(5, min(int(duration_minutes or 30), 8 * 60))

    meeting = Meeting(
        room_name=_new_room_name(),
        title=(title or "").strip()[:300] or "Meeting",
        description=(description or "").strip(),
        agenda=(agenda or "").strip(),
        created_by_id=str(user.get("db_id") or user.get("id") or ""),
        created_by_name=str(user.get("name") or "User"),
        scheduled_at=scheduled_at,
        duration_minutes=duration,
        timezone=(timezone_name or "UTC").strip() or "UTC",
        status="scheduled",
        recurrence_id=recurrence_id,
        recurrence_rule=recurrence_rule,
        recurrence_index=recurrence_index,
    )
    for email in attendee_emails or []:
        meeting.attendees.append(MeetingAttendee(email=email, response_token=_new_response_token()))

    db.add(meeting)
    db.commit()
    db.refresh(meeting)
    return _serialize(meeting)


def get_meeting(db: Session, *, meeting_id: str) -> Meeting:
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="not_found")
    return meeting


def _assert_editable(meeting: Meeting) -> None:
    """Shared guard for update/cancel: a meeting can only be changed before
    it starts, and never once it has been cancelled."""
    if meeting.status == "cancelled":
        raise HTTPException(status_code=409, detail="already_cancelled")
    if meeting.scheduled_at is None:
        raise HTTPException(status_code=400, detail="not_a_scheduled_meeting")
    if _as_utc(meeting.scheduled_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=409, detail="meeting_already_started")


def _resolve_following_targets(db: Session, meeting: Meeting) -> list[Meeting]:
    """Every row in `meeting`'s series from its own position onward that is
    still scheduled and still in the future - i.e. exactly the set "this and
    all following" is meant to affect. `meeting` itself is always included
    (it already passed _assert_editable, which guarantees it's scheduled and
    not yet started). Already-cancelled or already-started siblings, and
    anything with a smaller recurrence_index (the past of the series), are
    never touched, regardless of scope."""
    now = datetime.now(timezone.utc)
    stmt = select(Meeting).where(
        Meeting.recurrence_id == meeting.recurrence_id,
        Meeting.recurrence_index.isnot(None),
        Meeting.recurrence_index >= meeting.recurrence_index,
        Meeting.status == "scheduled",
        Meeting.scheduled_at.isnot(None),
        Meeting.scheduled_at >= now,
    )
    return list(db.scalars(stmt.order_by(Meeting.recurrence_index.asc())).all())


def _apply_update_to_meeting(
    meeting: Meeting,
    *,
    title: str | None,
    description: str | None,
    agenda: str | None,
    scheduled_at: datetime | None,
    duration_minutes: int | None,
    timezone_name: str | None,
    attendee_emails: list[str] | None,
) -> dict[str, list[str]]:
    """Mutates one Meeting row in place (no commit) and returns the
    added/removed attendee diff for it. Factored out of update_meeting so
    scope="following" can apply the exact same per-field logic to every
    affected occurrence in one batch, then commit once."""
    if title is not None:
        meeting.title = title.strip()[:300] or "Meeting"
    if description is not None:
        meeting.description = description.strip()
    if agenda is not None:
        meeting.agenda = agenda.strip()
    if scheduled_at is not None:
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        meeting.scheduled_at = scheduled_at
    if duration_minutes is not None:
        meeting.duration_minutes = max(5, min(int(duration_minutes), 8 * 60))
    if timezone_name is not None:
        meeting.timezone = timezone_name.strip() or "UTC"

    added: list[str] = []
    removed: list[str] = []
    if attendee_emails is not None:
        existing = {attendee.email: attendee for attendee in meeting.attendees}
        new_set = set(attendee_emails)
        removed = [email for email in existing if email not in new_set]
        added = [email for email in attendee_emails if email not in existing]
        for email in removed:
            meeting.attendees.remove(existing[email])
        for email in added:
            meeting.attendees.append(MeetingAttendee(email=email, response_token=_new_response_token()))

    return {"added_attendees": added, "removed_attendees": removed}


def update_meeting(
    db: Session,
    *,
    meeting_id: str,
    title: str | None = None,
    description: str | None = None,
    agenda: str | None = None,
    scheduled_at: datetime | None = None,
    duration_minutes: int | None = None,
    timezone_name: str | None = None,
    attendee_emails: list[str] | None = None,
    scope: str = "this",
) -> dict[str, Any]:
    """Updates `meeting_id`. `scope="following"` only means something when
    the target meeting has a non-null recurrence_id - it then also applies
    the same field changes to every later-or-equal, still-scheduled,
    still-future occurrence in its series (never past ones). A standalone
    meeting (recurrence_id is None) ignores `scope` entirely and behaves
    exactly as scope="this" always has.

    A `scheduled_at` change under scope="following" is applied as a *shift*:
    the delta between the old and new time for the target meeting is added
    to every other affected occurrence's own scheduled_at, preserving the
    series' spacing instead of collapsing every occurrence onto one instant.

    Returns the same top-level shape as before (keyed off the target meeting
    itself, for backwards compatibility) plus a new "instances" list with
    one entry per affected occurrence, which routes/meetings.py uses to run
    the calendar-invite sync for each of them."""
    meeting = get_meeting(db, meeting_id=meeting_id)
    _assert_editable(meeting)

    targets: list[Meeting] = [meeting]
    time_delta: timedelta | None = None
    if scope == "following" and meeting.recurrence_id:
        targets = _resolve_following_targets(db, meeting)
        if scheduled_at is not None:
            new_scheduled_at = scheduled_at if scheduled_at.tzinfo else scheduled_at.replace(tzinfo=timezone.utc)
            time_delta = new_scheduled_at - _as_utc(meeting.scheduled_at)

    diffs: dict[str, dict[str, list[str]]] = {}
    for target in targets:
        target_scheduled_at = scheduled_at
        if scheduled_at is not None and target.id != meeting.id and time_delta is not None:
            target_scheduled_at = _as_utc(target.scheduled_at) + time_delta
        diffs[target.id] = _apply_update_to_meeting(
            target,
            title=title,
            description=description,
            agenda=agenda,
            scheduled_at=target_scheduled_at,
            duration_minutes=duration_minutes,
            timezone_name=timezone_name,
            attendee_emails=attendee_emails,
        )

    db.commit()
    for target in targets:
        db.refresh(target)

    instances = [
        {
            "meeting": _serialize(target),
            "added_attendees": diffs[target.id]["added_attendees"],
            "removed_attendees": diffs[target.id]["removed_attendees"],
            "attendee_emails": [attendee.email for attendee in target.attendees],
            "outlook_event_id": target.outlook_event_id,
            "mailbox_org_event_uid": target.mailbox_org_event_uid,
        }
        for target in targets
    ]
    primary = next(instance for instance in instances if instance["meeting"]["id"] == meeting.id)
    return {**primary, "instances": instances}


def set_meeting_notes(db: Session, *, meeting_id: str, notes: str) -> dict[str, Any]:
    """Sets a meeting's post-meeting notes/minutes. Deliberately does not
    call _assert_editable: notes are typically written during or after the
    meeting, so they must stay settable regardless of scheduled_at or
    status (including on a cancelled meeting, e.g. to record why)."""
    meeting = get_meeting(db, meeting_id=meeting_id)
    meeting.notes = (notes or "").strip()
    db.commit()
    db.refresh(meeting)
    return _serialize(meeting)


# --- RSVP ----------------------------------------------------------------


def get_attendee_tokens(db: Session, *, meeting_id: str, emails: list[str]) -> dict[str, str]:
    """Maps each of `emails` (expected to be a subset of `meeting_id`'s
    current attendees) to its response_token, for routes/meetings.py to use
    when sending RSVP invite emails to newly added attendees."""
    if not emails:
        return {}
    stmt = select(MeetingAttendee).where(
        MeetingAttendee.meeting_id == meeting_id, MeetingAttendee.email.in_(emails)
    )
    return {row.email: row.response_token for row in db.scalars(stmt).all()}


def _rsvp_subject(title: str) -> str:
    return f"Einladung: {title or 'Meeting'}"


def _rsvp_body_text(
    *, title: str, scheduled_at: datetime | None, organizer_name: str, room_name: str, rsvp_url: str
) -> str:
    when = _as_utc(scheduled_at).strftime("%d.%m.%Y %H:%M UTC") if scheduled_at else ""
    organizer = organizer_name or DEFAULT_ORGANIZER_NAME
    return (
        f'{organizer} lädt dich zum Meeting "{title or "Meeting"}" ein ({when}).\n\n'
        f"Bitte sag zu oder ab: {rsvp_url}\n\n"
        f"Meeting-Link: {meeting_url(room_name)}"
    )


def send_meeting_rsvp_email(
    *,
    to_email: str,
    response_token: str,
    title: str,
    scheduled_at: datetime | None,
    organizer_name: str,
    room_name: str,
) -> bool:
    """Sends one attendee their RSVP token-link via the existing
    provider-agnostic send_plain_email (Resend/SMTP fallback, same as every
    other transactional email this app sends) - independent of, and in
    addition to, the Outlook/mailbox.org calendar invite sent alongside it."""
    settings = get_settings()
    rsvp_url = f"{settings.invite_base_url}/meetings/rsvp/{response_token}"
    return send_plain_email(
        to_email=to_email,
        subject=_rsvp_subject(title),
        body=_rsvp_body_text(
            title=title,
            scheduled_at=scheduled_at,
            organizer_name=organizer_name,
            room_name=room_name,
            rsvp_url=rsvp_url,
        ),
        settings=settings,
    )


def get_attendee_by_token(db: Session, *, token: str) -> MeetingAttendee:
    attendee = db.scalar(select(MeetingAttendee).where(MeetingAttendee.response_token == token))
    if not attendee:
        raise HTTPException(status_code=404, detail="not_found")
    return attendee


def rsvp_info(db: Session, *, token: str) -> dict[str, Any]:
    """Public (unauthenticated) view for the RSVP page - deliberately a
    minimal, separate shape from _serialize: it must never leak the rest of
    the attendee list or any other meeting detail to whoever holds this one
    token."""
    attendee = get_attendee_by_token(db, token=token)
    meeting = get_meeting(db, meeting_id=attendee.meeting_id)
    return {
        "title": meeting.title or "Meeting",
        "scheduled_at": _as_utc(meeting.scheduled_at).isoformat() if meeting.scheduled_at else None,
        "duration_minutes": meeting.duration_minutes,
        "timezone": meeting.timezone or "UTC",
        "organizer_name": meeting.created_by_name,
        "meeting_status": meeting.status or "scheduled",
        "your_status": attendee.status or "pending",
    }


def set_attendee_rsvp_status(db: Session, *, token: str, status: str) -> dict[str, Any]:
    attendee = get_attendee_by_token(db, token=token)
    attendee.status = status
    db.commit()
    return rsvp_info(db, token=token)


def set_meeting_external_ids(
    db: Session,
    *,
    meeting_id: str,
    outlook_event_id: str | None = None,
    mailbox_org_event_uid: str | None = None,
) -> None:
    """Persists the IDs returned by the Outlook/mailbox.org invite calls on
    the Meeting row, so a later edit/cancel can update or cancel the same
    external event instead of leaving a stale one behind."""
    meeting = get_meeting(db, meeting_id=meeting_id)
    if outlook_event_id is not None:
        meeting.outlook_event_id = outlook_event_id
    if mailbox_org_event_uid is not None:
        meeting.mailbox_org_event_uid = mailbox_org_event_uid
    db.commit()


def cancel_meeting(db: Session, *, meeting_id: str, scope: str = "this") -> dict[str, Any]:
    """Cancels `meeting_id`, and - under the same scope="following" rules as
    update_meeting above - every later-or-equal, still-scheduled, still-future
    occurrence in its series. A standalone meeting ignores `scope`."""
    meeting = get_meeting(db, meeting_id=meeting_id)
    _assert_editable(meeting)

    targets: list[Meeting] = [meeting]
    if scope == "following" and meeting.recurrence_id:
        targets = _resolve_following_targets(db, meeting)

    for target in targets:
        target.status = "cancelled"
    db.commit()
    for target in targets:
        db.refresh(target)

    instances = [
        {
            "meeting": _serialize(target),
            "attendee_emails": [attendee.email for attendee in target.attendees],
            "outlook_event_id": target.outlook_event_id,
            "mailbox_org_event_uid": target.mailbox_org_event_uid,
        }
        for target in targets
    ]
    primary = next(instance for instance in instances if instance["meeting"]["id"] == meeting.id)
    return {**primary, "instances": instances}


def list_recent_meetings(
    db: Session,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    offset: int = 0,
    search: str | None = None,
    attendee: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    status: str = "scheduled",
) -> list[dict[str, Any]]:
    """Instant calls, plus scheduled meetings whose time has already arrived
    - i.e. everything that's plausibly joinable right now. The "live" window
    check (ends_at >= now) is done in Python after the DB query, same as
    before, so offset/limit are also applied in Python, on the filtered
    list."""
    now = datetime.now(timezone.utc)
    offset = max(0, int(offset or 0))
    limit = _clamp_limit(limit)
    instant_cutoff = now - timedelta(hours=RECENT_WINDOW_HOURS)
    scheduled_lookback = now - timedelta(days=1)

    stmt = select(Meeting).where(
        or_(
            and_(Meeting.scheduled_at.is_(None), Meeting.created_at >= instant_cutoff),
            and_(Meeting.scheduled_at.isnot(None), Meeting.scheduled_at >= scheduled_lookback, Meeting.scheduled_at <= now),
        ),
    )
    stmt = _apply_status_filter(stmt, status)
    stmt = _apply_text_filters(stmt, search=search, attendee=attendee, date_from=date_from, date_to=date_to)

    rows = db.scalars(stmt.order_by(Meeting.created_at.desc())).all()

    live: list[Meeting] = []
    for row in rows:
        if row.scheduled_at is None:
            live.append(row)
            continue
        if row.status == "cancelled":
            # No "live" grace-window concept applies to a cancelled meeting
            # (it was excluded from the default query above already) - only
            # reached when status="all"/"cancelled" explicitly widened the
            # filter, in which case it belongs in the result as-is.
            live.append(row)
            continue
        ends_at = _as_utc(row.scheduled_at) + timedelta(minutes=(row.duration_minutes or 30) + LIVE_GRACE_MINUTES)
        if ends_at >= now:
            live.append(row)

    return [_serialize(row) for row in live[offset : offset + limit]]


def list_upcoming_meetings(
    db: Session,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    offset: int = 0,
    search: str | None = None,
    attendee: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    status: str = "scheduled",
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    offset = max(0, int(offset or 0))
    limit = _clamp_limit(limit)

    stmt = select(Meeting).where(Meeting.scheduled_at.isnot(None), Meeting.scheduled_at > now)
    stmt = _apply_status_filter(stmt, status)
    stmt = _apply_text_filters(stmt, search=search, attendee=attendee, date_from=date_from, date_to=date_to)

    rows = db.scalars(stmt.order_by(Meeting.scheduled_at.asc()).offset(offset).limit(limit)).all()
    return [_serialize(row) for row in rows]


def list_meeting_history(
    db: Session,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    offset: int = 0,
    search: str | None = None,
    attendee: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    status: str = "all",
) -> list[dict[str, Any]]:
    """Meetings that are no longer "upcoming": either their scheduled time
    has already passed, or they were cancelled (even if that cancellation
    happened before the original start time) - ordered most-recent-first.
    Unlike list_recent_meetings this is a straight SQL query (no live-window
    check), so offset/limit are applied at the DB level."""
    now = datetime.now(timezone.utc)
    offset = max(0, int(offset or 0))
    limit = _clamp_limit(limit)

    stmt = select(Meeting).where(
        Meeting.scheduled_at.isnot(None),
        or_(Meeting.scheduled_at < now, Meeting.status == "cancelled"),
    )
    stmt = _apply_status_filter(stmt, status)
    stmt = _apply_text_filters(stmt, search=search, attendee=attendee, date_from=date_from, date_to=date_to)

    rows = db.scalars(stmt.order_by(Meeting.scheduled_at.desc()).offset(offset).limit(limit)).all()
    return [_serialize(row) for row in rows]


def find_overlapping_meetings(
    db: Session,
    *,
    user_id: str,
    scheduled_at: datetime,
    duration_minutes: int,
    exclude_meeting_id: str | None = None,
) -> list[dict[str, Any]]:
    """Other still-scheduled meetings created by this same user whose time
    range overlaps [scheduled_at, scheduled_at + duration_minutes). Purely
    informational: callers (the check-conflicts route) show this as a
    non-blocking warning, it never prevents scheduling/updating a meeting.
    `exclude_meeting_id` lets editing a meeting skip comparing it against
    itself."""
    if not user_id:
        return []

    start = _as_utc(scheduled_at)
    duration = max(5, min(int(duration_minutes or 30), 8 * 60))
    end = start + timedelta(minutes=duration)

    stmt = select(Meeting).where(
        Meeting.created_by_id == user_id,
        Meeting.status == "scheduled",
        Meeting.scheduled_at.isnot(None),
    )
    if exclude_meeting_id:
        stmt = stmt.where(Meeting.id != exclude_meeting_id)

    overlapping: list[Meeting] = []
    for row in db.scalars(stmt).all():
        row_start = _as_utc(row.scheduled_at)
        row_end = row_start + timedelta(minutes=row.duration_minutes or 30)
        # Half-open interval overlap check: [start, end) intersects
        # [row_start, row_end) iff each starts before the other ends.
        if row_start < end and start < row_end:
            overlapping.append(row)

    overlapping.sort(key=lambda row: _as_utc(row.scheduled_at))
    return [
        {
            "id": row.id,
            "title": row.title or "Meeting",
            "scheduled_at": _as_utc(row.scheduled_at).isoformat(),
        }
        for row in overlapping
    ]


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_datetime(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics(meeting: Meeting, *, organizer_email: str, organizer_name: str) -> bytes:
    raw_start = meeting.scheduled_at or meeting.created_at or datetime.now(timezone.utc)
    start = _as_utc(raw_start)
    end = start + timedelta(minutes=meeting.duration_minutes or 30)
    url = meeting_url(meeting.room_name)
    description = f"Jitsi-Meeting beitreten: {url}"
    organizer_email = organizer_email or "no-reply@carbonauten.com"

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//elphen//Meetings//DE",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{meeting.id}@elphen",
        f"DTSTAMP:{_ics_datetime(datetime.now(timezone.utc))}",
        f"DTSTART:{_ics_datetime(start)}",
        f"DTEND:{_ics_datetime(end)}",
        f"SUMMARY:{_ics_escape(meeting.title or 'Meeting')}",
        f"DESCRIPTION:{_ics_escape(description)}",
        f"LOCATION:{_ics_escape(url)}",
        f"ORGANIZER;CN={_ics_escape(organizer_name or 'Organizer')}:mailto:{organizer_email}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


# --- email reminders ----------------------------------------------------


def find_meetings_needing_reminder(
    db: Session, *, window_minutes: int = DEFAULT_REMINDER_WINDOW_MINUTES
) -> list[Meeting]:
    """Still-scheduled meetings starting within the next `window_minutes`
    that haven't had a reminder attempted yet. The APScheduler job wired up
    in main.py calls this on a short interval, then send_meeting_reminder
    for each result.

    Cancelled meetings are excluded by the status="scheduled" filter alone -
    same column PR B's history/search already relies on. No recurrence
    special-casing is needed either: PR C materializes every occurrence of a
    recurring series as its own ordinary Meeting row (see
    generate_occurrence_datetimes), so a recurring occurrence is picked up
    exactly like a standalone meeting."""
    now = datetime.now(timezone.utc)
    window_end = now + timedelta(minutes=max(0, int(window_minutes or DEFAULT_REMINDER_WINDOW_MINUTES)))
    stmt = select(Meeting).where(
        Meeting.status == "scheduled",
        Meeting.scheduled_at.isnot(None),
        Meeting.scheduled_at >= now,
        Meeting.scheduled_at <= window_end,
        Meeting.reminder_sent_at.is_(None),
    )
    return list(db.scalars(stmt.order_by(Meeting.scheduled_at.asc())).all())


def _reminder_subject(meeting: Meeting) -> str:
    return f"Erinnerung: {meeting.title or 'Meeting'}"


def _reminder_body_text(meeting: Meeting) -> str:
    start = _as_utc(meeting.scheduled_at) if meeting.scheduled_at else None
    when = start.strftime("%d.%m.%Y %H:%M UTC") if start else ""
    return (
        f'Das Meeting "{meeting.title or "Meeting"}" beginnt in Kürze ({when}).\n\n'
        f"{meeting_url(meeting.room_name)}"
    )


async def _send_signal_reminder(db: Session, *, meeting: Meeting, organizer_id: str) -> bool:
    """Best-effort extra "note to self" Signal reminder to the organizer's
    own linked number - sent alongside, never instead of, the email
    reminder in send_meeting_reminder below, and never sent to attendees
    (plain e-mail addresses with no phone/account link - see the Meetings
    expansion plan's "nur Organisator" scope decision). Skipped silently
    (not an error, and never allowed to raise into the caller) if the
    feature flag is off, Signal isn't configured for this app at all, or
    the organizer simply hasn't linked an account."""
    from . import signal_service
    from .user_integration_store import get_user_integration, read_user_access_token

    settings = get_settings()
    if not settings.meeting_signal_reminders_enabled or not signal_service.signal_configured():
        return False

    row = get_user_integration(db, user_id=organizer_id, provider="signal")
    if not row:
        return False
    number = read_user_access_token(row)
    if not number:
        return False

    try:
        await signal_service.send_signal_message(
            db, user_id=organizer_id, to_number=number, text=_reminder_body_text(meeting)
        )
        return True
    except Exception:  # noqa: BLE001 - a Signal failure must never block/skip the email reminder
        logger.exception("Signal meeting reminder failed for meeting %s", meeting.id)
        return False


async def send_meeting_reminder(db: Session, *, meeting: Meeting) -> bool:
    """Sends a reminder email to the organizer (`created_by`) and every
    attendee of `meeting`. Tries the organizer's connected Outlook mail
    first (Graph sendMail - see outlook_service.send_reminder_email);
    if that isn't connected, or the send fails, falls back to the
    organizer's connected mailbox.org SMTP account (see
    mailbox_org_service.send_reminder_email) - same provider-preference
    convention the rest of the Meetings feature already uses for calendar
    invites. If the organizer has neither integration connected, sending is
    skipped - that's not an error.

    Also attempts an independent Signal "note to self" reminder to the
    organizer (see _send_signal_reminder) - a failure or skip on either
    channel never affects the other; the return value is true if either one
    actually sent.

    Always sets meeting.reminder_sent_at on the way out - sent, skipped, or
    failed alike - in a `finally`, so an unexpected exception from an
    integration call can't leave the meeting stuck being retried by every
    later scheduler tick forever (find_meetings_needing_reminder filters on
    reminder_sent_at IS NULL)."""
    from . import outlook_service
    from .mailbox_org_service import send_reminder_email as send_mailbox_org_reminder
    from .user_integration_store import get_user_integration

    email_sent = False
    signal_sent = False
    try:
        organizer_id = meeting.created_by_id or ""
        organizer = db.get(UserAccount, organizer_id) if organizer_id else None
        organizer_email = (organizer.email if organizer else "") or ""
        organizer_name = meeting.created_by_name or (organizer.name if organizer else "") or DEFAULT_ORGANIZER_NAME

        if organizer_id:
            signal_sent = await _send_signal_reminder(db, meeting=meeting, organizer_id=organizer_id)

        recipients = sorted(
            {attendee.email for attendee in (meeting.attendees or []) if attendee.email}
            | ({organizer_email} if organizer_email else set())
        )
        if not recipients or not organizer_id:
            return email_sent or signal_sent

        subject = _reminder_subject(meeting)
        body_text = _reminder_body_text(meeting)

        outlook_row = get_user_integration(db, user_id=organizer_id, provider="outlook")
        if outlook_row and outlook_row.mail_enabled:
            try:
                email_sent = await outlook_service.send_reminder_email(
                    db,
                    user_id=organizer_id,
                    to_emails=recipients,
                    subject=subject,
                    body_html=body_text.replace("\n", "<br/>"),
                )
            except Exception:  # noqa: BLE001 - never let a Graph failure block the mailbox.org fallback
                logger.exception("Outlook meeting reminder failed for meeting %s", meeting.id)
                email_sent = False

        if not email_sent:
            mailbox_row = get_user_integration(db, user_id=organizer_id, provider="mailbox_org")
            if mailbox_row and mailbox_row.mail_enabled:
                try:
                    email_sent = send_mailbox_org_reminder(
                        db,
                        user_id=organizer_id,
                        organizer_name=organizer_name,
                        to_emails=recipients,
                        subject=subject,
                        body_text=body_text,
                    )
                except Exception:  # noqa: BLE001 - still mark the meeting as handled below
                    logger.exception("mailbox.org meeting reminder failed for meeting %s", meeting.id)
                    email_sent = False

        return email_sent or signal_sent
    finally:
        meeting.reminder_sent_at = datetime.now(timezone.utc)
        db.commit()
