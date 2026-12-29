from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import Meeting, get_db
from ..dependencies import get_current_user
from ..meeting_service import (
    DEFAULT_LIST_LIMIT,
    MAX_LIST_LIMIT,
    RECURRENCE_FREQ_TO_RULE,
    build_ics,
    cancel_meeting,
    create_meeting,
    find_overlapping_meetings,
    generate_occurrence_datetimes,
    get_attendee_tokens,
    get_meeting,
    list_meeting_history,
    list_recent_meetings,
    list_upcoming_meetings,
    meeting_url,
    parse_attendee_emails,
    resolve_recurrence_count,
    rsvp_info,
    schedule_meeting,
    send_meeting_rsvp_email,
    set_attendee_rsvp_status,
    set_meeting_external_ids,
    set_meeting_notes,
    update_meeting,
)
from ..mailbox_org_service import (
    cancel_meeting_invite as cancel_mailbox_org_invite,
    notify_removed_attendees as notify_removed_mailbox_org_attendees,
    send_meeting_invite as send_mailbox_org_invite,
    update_meeting_invite as update_mailbox_org_invite,
)
from ..outlook_service import (
    cancel_outlook_calendar_event,
    create_outlook_calendar_event,
    update_outlook_calendar_event,
)
from ..roles import ADMIN_ROLES
from ..schemas import (
    MeetingConflictCheckRequest,
    MeetingCreateRequest,
    MeetingNotesUpdateRequest,
    MeetingRsvpStatusRequest,
    MeetingScheduleRequest,
    MeetingUpdateRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/meetings", tags=["meetings"])

StatusFilter = Literal["scheduled", "cancelled", "all"]


def _require_meeting_permission(meeting: Meeting, user: dict) -> None:
    """Only the meeting's creator or an it_master may edit/cancel it."""
    user_id = str(user.get("db_id") or user.get("id") or "")
    if meeting.created_by_id and meeting.created_by_id == user_id:
        return
    if user.get("role") in ADMIN_ROLES:
        return
    raise HTTPException(status_code=403, detail="forbidden")


def _send_rsvp_invites(db: Session, *, meeting: dict, emails: list[str]) -> None:
    """Sends an RSVP invite email (with that attendee's own token-link) to
    each of `emails` - best-effort, like the calendar-invite sync below: a
    delivery failure here must not fail the schedule/update request itself.
    Only ever called with newly added attendees, so an attendee who was
    already on the meeting never gets a second invite email."""
    if not emails:
        return
    tokens = get_attendee_tokens(db, meeting_id=meeting["id"], emails=emails)
    scheduled_at = datetime.fromisoformat(meeting["scheduled_at"]) if meeting["scheduled_at"] else None
    for email in emails:
        token = tokens.get(email)
        if not token:
            continue
        try:
            send_meeting_rsvp_email(
                to_email=email,
                response_token=token,
                title=meeting["title"],
                scheduled_at=scheduled_at,
                organizer_name=meeting["created_by_name"],
                room_name=meeting["room_name"],
            )
        except Exception:
            logger.exception("RSVP email failed to send to %s for meeting %s", email, meeting["id"])


# --- public RSVP routes (no auth - see schemas.MeetingRsvpStatusRequest and
# meeting_service.rsvp_info/set_attendee_rsvp_status) ----------------------


@router.get("/rsvp/{token}")
def meetings_rsvp_info(token: str, db: Session = Depends(get_db)) -> dict:
    return rsvp_info(db, token=token)


@router.post("/rsvp/{token}")
def meetings_rsvp_respond(token: str, payload: MeetingRsvpStatusRequest, db: Session = Depends(get_db)) -> dict:
    return set_attendee_rsvp_status(db, token=token, status=payload.status)


@router.get("")
def meetings_list(
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
    search: Optional[str] = Query(default=None, max_length=300),
    attendee: Optional[str] = Query(default=None, max_length=320),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    status: StatusFilter = Query(default="scheduled"),
    limit: int = Query(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> dict:
    rows = list_recent_meetings(
        db,
        limit=limit + 1,
        offset=offset,
        search=search,
        attendee=attendee,
        date_from=date_from,
        date_to=date_to,
        status=status,
    )
    return {"meetings": rows[:limit], "has_more": len(rows) > limit}


@router.get("/upcoming")
def meetings_upcoming(
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
    search: Optional[str] = Query(default=None, max_length=300),
    attendee: Optional[str] = Query(default=None, max_length=320),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    status: StatusFilter = Query(default="scheduled"),
    limit: int = Query(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> dict:
    rows = list_upcoming_meetings(
        db,
        limit=limit + 1,
        offset=offset,
        search=search,
        attendee=attendee,
        date_from=date_from,
        date_to=date_to,
        status=status,
    )
    return {"meetings": rows[:limit], "has_more": len(rows) > limit}


@router.get("/history")
def meetings_history(
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
    search: Optional[str] = Query(default=None, max_length=300),
    attendee: Optional[str] = Query(default=None, max_length=320),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    status: StatusFilter = Query(default="all"),
    limit: int = Query(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Past and/or cancelled meetings - same auth/shape as the two list
    endpoints above (any logged-in user; no extra role gate), just a
    different underlying query."""
    rows = list_meeting_history(
        db,
        limit=limit + 1,
        offset=offset,
        search=search,
        attendee=attendee,
        date_from=date_from,
        date_to=date_to,
        status=status,
    )
    return {"meetings": rows[:limit], "has_more": len(rows) > limit}


@router.post("/check-conflicts")
def meetings_check_conflicts(
    payload: MeetingConflictCheckRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    """Informational only - never blocks scheduling/updating a meeting. The
    frontend calls this as the user fills in the schedule form (and again
    right before submitting an edit) to show a non-blocking double-booking
    warning inside MeetingScheduleModal."""
    user_id = str(user.get("db_id") or user.get("id") or "")
    conflicts = find_overlapping_meetings(
        db,
        user_id=user_id,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        exclude_meeting_id=payload.exclude_meeting_id,
    )
    return {"conflicts": conflicts}


@router.post("")
def meetings_create(
    payload: MeetingCreateRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    return {"meeting": create_meeting(db, user=user, title=payload.title)}


async def _sync_calendar_for_schedule(
    db: Session,
    *,
    user: dict,
    meeting: dict,
    scheduled_at: datetime,
    duration_minutes: int,
    attendee_emails: list[str],
) -> tuple[bool, bool]:
    """Creates the Outlook event / mailbox.org invite for one newly
    scheduled meeting. Used both for a standalone meeting and, once per
    occurrence, for a recurring series (see _schedule_recurring_meetings) -
    each occurrence gets its own independent calendar event via this exact
    same flow, not a single shared recurring event."""
    if not attendee_emails:
        return False, False

    end_at = scheduled_at + timedelta(minutes=duration_minutes)
    room_url = meeting_url(meeting["room_name"])
    outlook_event_id = await create_outlook_calendar_event(
        db,
        user_id=str(user.get("db_id") or ""),
        subject=meeting["title"],
        start=scheduled_at,
        end=end_at,
        body_html=f'<p>Jitsi-Meeting beitreten: <a href="{room_url}">{room_url}</a></p>',
        location=room_url,
        attendee_emails=attendee_emails,
    )
    outlook_invited = bool(outlook_event_id)
    mailbox_org_invited, mailbox_org_event_uid = send_mailbox_org_invite(
        db,
        user_id=str(user.get("db_id") or ""),
        organizer_name=str(user.get("name") or "User"),
        title=meeting["title"],
        start=scheduled_at,
        end=end_at,
        meeting_url=room_url,
        attendee_emails=attendee_emails,
    )
    if outlook_event_id or mailbox_org_event_uid:
        set_meeting_external_ids(
            db,
            meeting_id=meeting["id"],
            outlook_event_id=outlook_event_id,
            mailbox_org_event_uid=mailbox_org_event_uid,
        )
    return outlook_invited, mailbox_org_invited


async def _schedule_recurring_meetings(
    db: Session,
    *,
    user: dict,
    payload: MeetingScheduleRequest,
    attendee_emails: list[str],
) -> dict[str, Any]:
    """Materializes a recurring series as one ordinary Meeting row per
    occurrence (see meeting_service.generate_occurrence_datetimes for the
    DST-safe math and the module docstring for why this is materialized
    rows rather than a native recurring calendar event). Each occurrence
    goes through schedule_meeting + _sync_calendar_for_schedule exactly like
    a standalone meeting would - a calendar-invite failure on one occurrence
    is logged and skipped, not allowed to abort generating the rest of the
    series."""
    recurrence = payload.recurrence
    assert recurrence is not None  # only called when payload.recurrence is set

    occurrence_count = resolve_recurrence_count(
        payload.scheduled_at,
        timezone_name=payload.timezone,
        freq=recurrence.freq,
        count=recurrence.count,
        until=recurrence.until,
    )
    occurrences = generate_occurrence_datetimes(
        payload.scheduled_at,
        timezone_name=payload.timezone,
        freq=recurrence.freq,
        count=occurrence_count,
    )

    recurrence_id = str(uuid4())
    recurrence_rule = RECURRENCE_FREQ_TO_RULE[recurrence.freq]

    meetings: list[dict] = []
    outlook_invited = False
    mailbox_org_invited = False
    for index, occurrence_at in enumerate(occurrences):
        meeting = schedule_meeting(
            db,
            user=user,
            title=payload.title,
            description=payload.description,
            agenda=payload.agenda,
            scheduled_at=occurrence_at,
            duration_minutes=payload.duration_minutes,
            timezone_name=payload.timezone,
            attendee_emails=attendee_emails,
            recurrence_id=recurrence_id,
            recurrence_rule=recurrence_rule,
            recurrence_index=index,
        )
        meetings.append(meeting)
        _send_rsvp_invites(db, meeting=meeting, emails=attendee_emails)

        try:
            instance_outlook_invited, instance_mailbox_org_invited = await _sync_calendar_for_schedule(
                db,
                user=user,
                meeting=meeting,
                scheduled_at=occurrence_at,
                duration_minutes=payload.duration_minutes,
                attendee_emails=attendee_emails,
            )
        except Exception:
            # Non-blocking by design - one occurrence's calendar invite
            # failing (e.g. a transient Graph/CalDAV error) must not stop
            # the rest of the series from being created.
            logger.exception(
                "calendar invite failed for recurring meeting occurrence %s (series %s)", index, recurrence_id
            )
            continue

        outlook_invited = outlook_invited or instance_outlook_invited
        mailbox_org_invited = mailbox_org_invited or instance_mailbox_org_invited

    return {
        "meeting": meetings[0],
        "meetings": meetings,
        "attendee_emails": attendee_emails,
        "outlook_invited": outlook_invited,
        "mailbox_org_invited": mailbox_org_invited,
    }


@router.post("/schedule")
async def meetings_schedule(
    payload: MeetingScheduleRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    attendee_emails = parse_attendee_emails(payload.attendees)

    if payload.recurrence is not None:
        return await _schedule_recurring_meetings(db, user=user, payload=payload, attendee_emails=attendee_emails)

    meeting = schedule_meeting(
        db,
        user=user,
        title=payload.title,
        description=payload.description,
        agenda=payload.agenda,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        timezone_name=payload.timezone,
        attendee_emails=attendee_emails,
    )
    _send_rsvp_invites(db, meeting=meeting, emails=attendee_emails)
    outlook_invited, mailbox_org_invited = await _sync_calendar_for_schedule(
        db,
        user=user,
        meeting=meeting,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        attendee_emails=attendee_emails,
    )

    return {
        "meeting": meeting,
        "attendee_emails": attendee_emails,
        "outlook_invited": outlook_invited,
        "mailbox_org_invited": mailbox_org_invited,
    }


async def _sync_calendar_for_update(db: Session, *, user: dict, instance: dict[str, Any]) -> tuple[bool, bool]:
    """Runs the existing Outlook/mailbox.org create-or-update dance for one
    meeting instance. Shared between a plain PATCH (one instance) and the
    scope="following" bulk path in meetings_update (one call per affected
    occurrence), since each occurrence owns its own calendar event - see the
    materialized-occurrences design in meeting_service.py."""
    meeting = instance["meeting"]
    current_attendees = instance["attendee_emails"]
    removed_attendees = instance["removed_attendees"]

    outlook_updated = False
    mailbox_org_updated = False
    new_outlook_event_id: str | None = None
    new_mailbox_org_event_uid: str | None = None

    if not meeting["scheduled_at"]:
        return outlook_updated, mailbox_org_updated

    start_at = datetime.fromisoformat(meeting["scheduled_at"])
    end_at = start_at + timedelta(minutes=meeting["duration_minutes"])
    room_url = meeting_url(meeting["room_name"])
    body_html = f'<p>Jitsi-Meeting beitreten: <a href="{room_url}">{room_url}</a></p>'
    organizer_name = str(user.get("name") or "User")
    user_id = str(user.get("db_id") or "")

    if instance["outlook_event_id"]:
        outlook_updated = await update_outlook_calendar_event(
            db,
            user_id=user_id,
            event_id=instance["outlook_event_id"],
            subject=meeting["title"],
            start=start_at,
            end=end_at,
            body_html=body_html,
            location=room_url,
            attendee_emails=current_attendees,
        )
    elif current_attendees:
        # No Outlook event yet - this edit may be the one that adds the
        # meeting's first attendees, so create (not update) the event,
        # same as meetings_schedule does on first scheduling.
        new_outlook_event_id = await create_outlook_calendar_event(
            db,
            user_id=user_id,
            subject=meeting["title"],
            start=start_at,
            end=end_at,
            body_html=body_html,
            location=room_url,
            attendee_emails=current_attendees,
        )
        outlook_updated = bool(new_outlook_event_id)

    if instance["mailbox_org_event_uid"]:
        mailbox_org_updated = update_mailbox_org_invite(
            db,
            user_id=user_id,
            uid=instance["mailbox_org_event_uid"],
            organizer_name=organizer_name,
            title=meeting["title"],
            start=start_at,
            end=end_at,
            meeting_url=room_url,
            attendee_emails=current_attendees,
        )
    elif current_attendees:
        # Same situation as Outlook above, mirrored for mailbox.org: no
        # invite exists yet, so this is a create, not an update.
        mailbox_org_updated, new_mailbox_org_event_uid = send_mailbox_org_invite(
            db,
            user_id=user_id,
            organizer_name=organizer_name,
            title=meeting["title"],
            start=start_at,
            end=end_at,
            meeting_url=room_url,
            attendee_emails=current_attendees,
        )

    if new_outlook_event_id or new_mailbox_org_event_uid:
        set_meeting_external_ids(
            db,
            meeting_id=meeting["id"],
            outlook_event_id=new_outlook_event_id,
            mailbox_org_event_uid=new_mailbox_org_event_uid,
        )

    # Outlook attendees who were removed are notified automatically by
    # Graph itself when update_outlook_calendar_event's PATCH above drops
    # them from the attendee list - no extra call needed there. The
    # mailbox.org/CalDAV path has no equivalent built-in notification, so
    # removed attendees need an explicit cancel notice here (as long as
    # an invite for this meeting was actually sent before).
    if removed_attendees and instance["mailbox_org_event_uid"]:
        notify_removed_mailbox_org_attendees(
            db,
            user_id=user_id,
            uid=instance["mailbox_org_event_uid"],
            organizer_name=organizer_name,
            title=meeting["title"],
            start=start_at,
            end=end_at,
            meeting_url=room_url,
            removed_emails=removed_attendees,
        )

    return outlook_updated, mailbox_org_updated


@router.patch("/{meeting_id}")
async def meetings_update(
    meeting_id: str,
    payload: MeetingUpdateRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    row = get_meeting(db, meeting_id=meeting_id)
    _require_meeting_permission(row, user)

    attendee_emails = parse_attendee_emails(payload.attendees) if payload.attendees is not None else None
    result = update_meeting(
        db,
        meeting_id=meeting_id,
        title=payload.title,
        description=payload.description,
        agenda=payload.agenda,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        timezone_name=payload.timezone,
        attendee_emails=attendee_emails,
        scope=payload.scope,
    )

    meeting = result["meeting"]
    current_attendees = result["attendee_emails"]

    outlook_updated = False
    mailbox_org_updated = False
    for instance in result["instances"]:
        _send_rsvp_invites(db, meeting=instance["meeting"], emails=instance["added_attendees"])
        instance_outlook_updated, instance_mailbox_org_updated = await _sync_calendar_for_update(
            db, user=user, instance=instance
        )
        outlook_updated = outlook_updated or instance_outlook_updated
        mailbox_org_updated = mailbox_org_updated or instance_mailbox_org_updated

    return {
        "meeting": meeting,
        "attendee_emails": current_attendees,
        "outlook_updated": outlook_updated,
        "mailbox_org_updated": mailbox_org_updated,
    }


@router.patch("/{meeting_id}/notes")
def meetings_update_notes(
    meeting_id: str,
    payload: MeetingNotesUpdateRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    # Deliberately does not call _assert_editable (via update_meeting) - notes
    # may be written during or after the meeting, including on one that has
    # already started, ended, or been cancelled. Same creator-or-it_master
    # permission as every other meeting mutation, though.
    row = get_meeting(db, meeting_id=meeting_id)
    _require_meeting_permission(row, user)

    meeting = set_meeting_notes(db, meeting_id=meeting_id, notes=payload.notes)
    return {"meeting": meeting}


async def _sync_calendar_for_cancel(db: Session, *, user: dict, instance: dict[str, Any]) -> tuple[bool, bool]:
    """Runs the existing Outlook/mailbox.org cancellation for one meeting
    instance. Shared between a plain cancel (one instance) and the
    scope="following" bulk path in meetings_cancel."""
    meeting = instance["meeting"]
    attendee_emails = instance["attendee_emails"]

    outlook_cancelled = False
    mailbox_org_cancelled = False
    if instance["outlook_event_id"]:
        outlook_cancelled = await cancel_outlook_calendar_event(
            db,
            user_id=str(user.get("db_id") or ""),
            event_id=instance["outlook_event_id"],
        )
    if instance["mailbox_org_event_uid"] and meeting["scheduled_at"]:
        start_at = datetime.fromisoformat(meeting["scheduled_at"])
        end_at = start_at + timedelta(minutes=meeting["duration_minutes"])
        mailbox_org_cancelled = cancel_mailbox_org_invite(
            db,
            user_id=str(user.get("db_id") or ""),
            uid=instance["mailbox_org_event_uid"],
            organizer_name=str(user.get("name") or "User"),
            title=meeting["title"],
            start=start_at,
            end=end_at,
            meeting_url=meeting_url(meeting["room_name"]),
            attendee_emails=attendee_emails,
        )
    return outlook_cancelled, mailbox_org_cancelled


@router.post("/{meeting_id}/cancel")
async def meetings_cancel(
    meeting_id: str,
    scope: Literal["this", "following"] = Query(default="this"),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    row = get_meeting(db, meeting_id=meeting_id)
    _require_meeting_permission(row, user)

    result = cancel_meeting(db, meeting_id=meeting_id, scope=scope)
    meeting = result["meeting"]

    outlook_cancelled = False
    mailbox_org_cancelled = False
    for instance in result["instances"]:
        instance_outlook_cancelled, instance_mailbox_org_cancelled = await _sync_calendar_for_cancel(
            db, user=user, instance=instance
        )
        outlook_cancelled = outlook_cancelled or instance_outlook_cancelled
        mailbox_org_cancelled = mailbox_org_cancelled or instance_mailbox_org_cancelled

    return {
        "meeting": meeting,
        "outlook_cancelled": outlook_cancelled,
        "mailbox_org_cancelled": mailbox_org_cancelled,
    }


@router.get("/{meeting_id}/ics")
def meetings_ics(
    meeting_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> Response:
    meeting = get_meeting(db, meeting_id=meeting_id)
    content = build_ics(
        meeting,
        organizer_email=str(user.get("email") or ""),
        organizer_name=str(user.get("name") or ""),
    )
    return Response(
        content=content,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="{meeting.room_name}.ics"'},
    )
