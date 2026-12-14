from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import Meeting, get_db
from ..dependencies import get_current_user
from ..meeting_service import (
    DEFAULT_LIST_LIMIT,
    MAX_LIST_LIMIT,
    build_ics,
    cancel_meeting,
    create_meeting,
    find_overlapping_meetings,
    get_meeting,
    list_meeting_history,
    list_recent_meetings,
    list_upcoming_meetings,
    meeting_url,
    parse_attendee_emails,
    schedule_meeting,
    set_meeting_external_ids,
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
    MeetingScheduleRequest,
    MeetingUpdateRequest,
)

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


@router.post("/schedule")
async def meetings_schedule(
    payload: MeetingScheduleRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    attendee_emails = parse_attendee_emails(payload.attendees)
    meeting = schedule_meeting(
        db,
        user=user,
        title=payload.title,
        description=payload.description,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        timezone_name=payload.timezone,
        attendee_emails=attendee_emails,
    )

    outlook_invited = False
    mailbox_org_invited = False
    if attendee_emails:
        row = get_meeting(db, meeting_id=meeting["id"])
        end_at = payload.scheduled_at + timedelta(minutes=payload.duration_minutes)
        room_url = meeting_url(row.room_name)
        outlook_event_id = await create_outlook_calendar_event(
            db,
            user_id=str(user.get("db_id") or ""),
            subject=meeting["title"],
            start=payload.scheduled_at,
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
            start=payload.scheduled_at,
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

    return {
        "meeting": meeting,
        "attendee_emails": attendee_emails,
        "outlook_invited": outlook_invited,
        "mailbox_org_invited": mailbox_org_invited,
    }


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
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        timezone_name=payload.timezone,
        attendee_emails=attendee_emails,
    )

    meeting = result["meeting"]
    current_attendees = result["attendee_emails"]
    removed_attendees = result["removed_attendees"]

    outlook_updated = False
    mailbox_org_updated = False
    new_outlook_event_id: str | None = None
    new_mailbox_org_event_uid: str | None = None

    if meeting["scheduled_at"]:
        start_at = datetime.fromisoformat(meeting["scheduled_at"])
        end_at = start_at + timedelta(minutes=meeting["duration_minutes"])
        room_url = meeting_url(meeting["room_name"])
        body_html = f'<p>Jitsi-Meeting beitreten: <a href="{room_url}">{room_url}</a></p>'
        organizer_name = str(user.get("name") or "User")
        user_id = str(user.get("db_id") or "")

        if result["outlook_event_id"]:
            outlook_updated = await update_outlook_calendar_event(
                db,
                user_id=user_id,
                event_id=result["outlook_event_id"],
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

        if result["mailbox_org_event_uid"]:
            mailbox_org_updated = update_mailbox_org_invite(
                db,
                user_id=user_id,
                uid=result["mailbox_org_event_uid"],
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
                meeting_id=meeting_id,
                outlook_event_id=new_outlook_event_id,
                mailbox_org_event_uid=new_mailbox_org_event_uid,
            )

        # Outlook attendees who were removed are notified automatically by
        # Graph itself when update_outlook_calendar_event's PATCH above drops
        # them from the attendee list - no extra call needed there. The
        # mailbox.org/CalDAV path has no equivalent built-in notification, so
        # removed attendees need an explicit cancel notice here (as long as
        # an invite for this meeting was actually sent before).
        if removed_attendees and result["mailbox_org_event_uid"]:
            notify_removed_mailbox_org_attendees(
                db,
                user_id=user_id,
                uid=result["mailbox_org_event_uid"],
                organizer_name=organizer_name,
                title=meeting["title"],
                start=start_at,
                end=end_at,
                meeting_url=room_url,
                removed_emails=removed_attendees,
            )

    return {
        "meeting": meeting,
        "attendee_emails": current_attendees,
        "outlook_updated": outlook_updated,
        "mailbox_org_updated": mailbox_org_updated,
    }


@router.post("/{meeting_id}/cancel")
async def meetings_cancel(
    meeting_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    row = get_meeting(db, meeting_id=meeting_id)
    _require_meeting_permission(row, user)

    result = cancel_meeting(db, meeting_id=meeting_id)
    meeting = result["meeting"]
    attendee_emails = result["attendee_emails"]

    outlook_cancelled = False
    mailbox_org_cancelled = False
    if result["outlook_event_id"]:
        outlook_cancelled = await cancel_outlook_calendar_event(
            db,
            user_id=str(user.get("db_id") or ""),
            event_id=result["outlook_event_id"],
        )
    if result["mailbox_org_event_uid"] and meeting["scheduled_at"]:
        start_at = datetime.fromisoformat(meeting["scheduled_at"])
        end_at = start_at + timedelta(minutes=meeting["duration_minutes"])
        mailbox_org_cancelled = cancel_mailbox_org_invite(
            db,
            user_id=str(user.get("db_id") or ""),
            uid=result["mailbox_org_event_uid"],
            organizer_name=str(user.get("name") or "User"),
            title=meeting["title"],
            start=start_at,
            end=end_at,
            meeting_url=meeting_url(meeting["room_name"]),
            attendee_emails=attendee_emails,
        )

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
