from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch


def _seed_distinct_user(email: str, role: str = "editor") -> None:
    """Like tests.conftest._seed_password_user, but gives each email its own
    entra_id - the shared helper hardcodes "test-user-001", which collides
    (UNIQUE constraint on entra_id) once a test needs two genuinely distinct
    user accounts, e.g. to check that one user cannot edit another's
    meeting."""
    from sqlalchemy import select

    from app.database import UserAccount, _SessionLocal
    from app.password_service import hash_password
    from tests.conftest import TEST_PASSWORD

    db = _SessionLocal()
    try:
        user = db.scalar(select(UserAccount).where(UserAccount.email == email))
        if user is None:
            user = UserAccount(
                entra_id=f"test-user-{email}",
                email=email,
                name=email,
                role=role,
                password_hash=hash_password(TEST_PASSWORD),
                is_active=True,
            )
            db.add(user)
        else:
            user.password_hash = hash_password(TEST_PASSWORD)
            user.role = role
            user.is_active = True
        db.commit()
    finally:
        db.close()


def test_schedule_meeting_via_api_without_attendees(auth_client):
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = auth_client.post(
        "/api/meetings/schedule",
        json={"title": "Planning", "scheduled_at": future, "duration_minutes": 30, "attendees": []},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["meeting"]["title"] == "Planning"
    assert payload["attendee_emails"] == []
    assert payload["outlook_invited"] is False


def test_scheduled_meeting_appears_in_upcoming_endpoint(auth_client):
    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    created = auth_client.post(
        "/api/meetings/schedule",
        json={"title": "Review", "scheduled_at": future, "duration_minutes": 45, "attendees": []},
    )
    meeting_id = created.json()["meeting"]["id"]

    upcoming = auth_client.get("/api/meetings/upcoming")
    assert upcoming.status_code == 200
    ids = [m["id"] for m in upcoming.json()["meetings"]]
    assert meeting_id in ids


def test_download_ics_for_scheduled_meeting(auth_client):
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    created = auth_client.post(
        "/api/meetings/schedule",
        json={"title": "Board Meeting", "scheduled_at": future, "duration_minutes": 60, "attendees": []},
    )
    meeting_id = created.json()["meeting"]["id"]

    ics_response = auth_client.get(f"/api/meetings/{meeting_id}/ics")
    assert ics_response.status_code == 200
    assert ics_response.headers["content-type"].startswith("text/calendar")
    assert b"SUMMARY:Board Meeting" in ics_response.content


def test_schedule_meeting_requires_login(client):
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = client.post(
        "/api/meetings/schedule",
        json={"title": "x", "scheduled_at": future, "duration_minutes": 30, "attendees": []},
    )
    assert response.status_code == 401


def test_schedule_meeting_rejects_invalid_duration(auth_client):
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = auth_client.post(
        "/api/meetings/schedule",
        json={"title": "x", "scheduled_at": future, "duration_minutes": 0, "attendees": []},
    )
    assert response.status_code == 422


# --- PATCH /{meeting_id} and POST /{meeting_id}/cancel ----------------------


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


def test_update_meeting_via_api(auth_client):
    meeting = _schedule(auth_client, title="Original", attendees=["anna@example.com"])

    response = auth_client.patch(
        f"/api/meetings/{meeting['id']}",
        json={"title": "Updated", "attendees": ["ben@example.com"]},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["meeting"]["title"] == "Updated"
    assert payload["attendee_emails"] == ["ben@example.com"]


def test_update_meeting_404_for_unknown_meeting(auth_client):
    response = auth_client.patch("/api/meetings/does-not-exist", json={"title": "x"})
    assert response.status_code == 404


def test_update_meeting_409_once_started(auth_client):
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    meeting = _schedule(auth_client, title="Started", scheduled_at=past)

    response = auth_client.patch(f"/api/meetings/{meeting['id']}", json={"title": "Too late"})
    assert response.status_code == 409
    assert response.json()["code"] == "meeting_already_started"


def test_update_meeting_requires_login(client):
    response = client.patch("/api/meetings/does-not-exist", json={"title": "x"})
    assert response.status_code == 401


def test_update_meeting_403_for_other_user_without_it_master(client):
    from tests.conftest import _login

    _seed_distinct_user("owner@example.com", role="editor")
    _login(client, email="owner@example.com")
    meeting = _schedule(client, title="Owner's meeting")

    _seed_distinct_user("other@example.com", role="editor")
    _login(client, email="other@example.com")
    response = client.patch(f"/api/meetings/{meeting['id']}", json={"title": "Hijack"})
    assert response.status_code == 403


def test_cancel_meeting_via_api(auth_client):
    meeting = _schedule(auth_client, title="To cancel")

    response = auth_client.post(f"/api/meetings/{meeting['id']}/cancel")
    assert response.status_code == 200
    assert response.json()["meeting"]["status"] == "cancelled"

    upcoming = auth_client.get("/api/meetings/upcoming")
    ids = [m["id"] for m in upcoming.json()["meetings"]]
    assert meeting["id"] not in ids


def test_cancel_meeting_404_for_unknown_meeting(auth_client):
    response = auth_client.post("/api/meetings/does-not-exist/cancel")
    assert response.status_code == 404


def test_cancel_meeting_409_when_already_cancelled(auth_client):
    meeting = _schedule(auth_client, title="Twice")
    first = auth_client.post(f"/api/meetings/{meeting['id']}/cancel")
    assert first.status_code == 200

    second = auth_client.post(f"/api/meetings/{meeting['id']}/cancel")
    assert second.status_code == 409
    assert second.json()["code"] == "already_cancelled"


def test_cancel_meeting_requires_login(client):
    response = client.post("/api/meetings/does-not-exist/cancel")
    assert response.status_code == 401


def test_cancel_meeting_403_for_other_user_without_it_master(client):
    from tests.conftest import _login

    _seed_distinct_user("owner2@example.com", role="editor")
    _login(client, email="owner2@example.com")
    meeting = _schedule(client, title="Owner's meeting")

    _seed_distinct_user("other2@example.com", role="editor")
    _login(client, email="other2@example.com")
    response = client.post(f"/api/meetings/{meeting['id']}/cancel")
    assert response.status_code == 403


def test_it_master_can_cancel_other_users_meeting(client, monkeypatch):
    from tests.conftest import _login

    _seed_distinct_user("creator3@example.com", role="editor")
    _login(client, email="creator3@example.com")
    meeting = _schedule(client, title="Someone else's meeting")

    monkeypatch.setenv("IT_ADMIN_EMAILS", "admin3@example.com")
    from app.config import get_settings

    get_settings.cache_clear()
    _seed_distinct_user("admin3@example.com", role="editor")
    _login(client, email="admin3@example.com")

    response = client.post(f"/api/meetings/{meeting['id']}/cancel")
    assert response.status_code == 200
    assert response.json()["meeting"]["status"] == "cancelled"
    get_settings.cache_clear()


# --- invite sync on edit (review findings follow-up) ------------------------


def _set_external_ids(*, meeting_id: str, outlook_event_id=None, mailbox_org_event_uid=None) -> None:
    from app.database import _SessionLocal
    from app.meeting_service import set_meeting_external_ids

    db = _SessionLocal()
    try:
        set_meeting_external_ids(
            db,
            meeting_id=meeting_id,
            outlook_event_id=outlook_event_id,
            mailbox_org_event_uid=mailbox_org_event_uid,
        )
    finally:
        db.close()


def test_adding_first_attendees_creates_invites_not_updates(auth_client):
    """Regression test for the bug where editing a previously attendee-less
    meeting to add its first attendees never invited anyone: the PATCH
    handler only ever called the update_* functions, never create_*."""
    meeting = _schedule(auth_client, title="No attendees yet", attendees=[])

    with (
        patch(
            "app.routes.meetings.create_outlook_calendar_event",
            new=AsyncMock(return_value="outlook-evt-1"),
        ) as create_outlook,
        patch(
            "app.routes.meetings.update_outlook_calendar_event",
            new=AsyncMock(return_value=True),
        ) as update_outlook,
        patch(
            "app.routes.meetings.send_mailbox_org_invite",
            return_value=(True, "mbx-uid-1"),
        ) as send_mailbox,
        patch(
            "app.routes.meetings.update_mailbox_org_invite",
            return_value=True,
        ) as update_mailbox,
    ):
        response = auth_client.patch(
            f"/api/meetings/{meeting['id']}",
            json={"attendees": ["anna@example.com"]},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["attendee_emails"] == ["anna@example.com"]
    assert payload["outlook_updated"] is True
    assert payload["mailbox_org_updated"] is True

    create_outlook.assert_called_once()
    update_outlook.assert_not_called()
    send_mailbox.assert_called_once()
    update_mailbox.assert_not_called()

    # the newly-returned ids must be persisted so a later edit updates the
    # same event instead of creating yet another one.
    from app.database import _SessionLocal
    from app.meeting_service import get_meeting

    db = _SessionLocal()
    try:
        row = get_meeting(db, meeting_id=meeting["id"])
        assert row.outlook_event_id == "outlook-evt-1"
        assert row.mailbox_org_event_uid == "mbx-uid-1"
    finally:
        db.close()


def test_editing_meeting_with_existing_invite_updates_not_creates(auth_client):
    """Companion to the above: once an invite already exists, editing the
    meeting must keep calling update_*, not switch to create_*."""
    meeting = _schedule(auth_client, title="Has invite", attendees=["anna@example.com"])
    _set_external_ids(
        meeting_id=meeting["id"], outlook_event_id="outlook-evt-0", mailbox_org_event_uid="mbx-uid-0"
    )

    with (
        patch(
            "app.routes.meetings.create_outlook_calendar_event",
            new=AsyncMock(return_value="outlook-evt-should-not-be-used"),
        ) as create_outlook,
        patch(
            "app.routes.meetings.update_outlook_calendar_event",
            new=AsyncMock(return_value=True),
        ) as update_outlook,
        patch(
            "app.routes.meetings.send_mailbox_org_invite",
            return_value=(True, "mbx-uid-should-not-be-used"),
        ) as send_mailbox,
        patch(
            "app.routes.meetings.update_mailbox_org_invite",
            return_value=True,
        ) as update_mailbox,
    ):
        response = auth_client.patch(
            f"/api/meetings/{meeting['id']}",
            json={"attendees": ["anna@example.com", "ben@example.com"]},
        )

    assert response.status_code == 200
    create_outlook.assert_not_called()
    update_outlook.assert_called_once()
    send_mailbox.assert_not_called()
    update_mailbox.assert_called_once()


def test_removing_attendee_notifies_removed_mailbox_org_attendee(auth_client):
    """Regression test for update_meeting's removed_attendees being computed
    but never used: mailbox.org/CalDAV has no attendee-diff notification of
    its own like Graph does, so the removed attendee must get an explicit
    cancel notice."""
    meeting = _schedule(auth_client, title="Dropping someone", attendees=["anna@example.com", "ben@example.com"])
    _set_external_ids(meeting_id=meeting["id"], mailbox_org_event_uid="mbx-uid-existing")

    with (
        patch(
            "app.routes.meetings.create_outlook_calendar_event",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.routes.meetings.send_mailbox_org_invite",
            return_value=(False, None),
        ),
        patch(
            "app.routes.meetings.update_mailbox_org_invite",
            return_value=True,
        ) as update_mailbox,
        patch(
            "app.routes.meetings.notify_removed_mailbox_org_attendees",
            return_value=True,
        ) as notify_removed,
    ):
        response = auth_client.patch(
            f"/api/meetings/{meeting['id']}",
            json={"attendees": ["anna@example.com"]},
        )

    assert response.status_code == 200
    assert response.json()["attendee_emails"] == ["anna@example.com"]

    update_mailbox.assert_called_once()
    assert update_mailbox.call_args.kwargs["attendee_emails"] == ["anna@example.com"]

    notify_removed.assert_called_once()
    assert notify_removed.call_args.kwargs["uid"] == "mbx-uid-existing"
    assert notify_removed.call_args.kwargs["removed_emails"] == ["ben@example.com"]


def test_removing_attendee_skips_notice_when_no_mailbox_org_invite_exists(auth_client):
    """No mailbox.org invite was ever sent for this meeting, so there's
    nobody to notify - the new call must not fire."""
    meeting = _schedule(auth_client, title="Never invited via mailbox.org", attendees=["anna@example.com"])

    with (
        patch(
            "app.routes.meetings.create_outlook_calendar_event",
            new=AsyncMock(return_value=None),
        ),
        patch("app.routes.meetings.send_mailbox_org_invite", return_value=(False, None)),
        patch(
            "app.routes.meetings.notify_removed_mailbox_org_attendees",
            return_value=True,
        ) as notify_removed,
    ):
        response = auth_client.patch(
            f"/api/meetings/{meeting['id']}",
            json={"attendees": []},
        )

    assert response.status_code == 200
    notify_removed.assert_not_called()


def test_schedule_meeting_rejects_oversized_attendee_list(auth_client):
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = auth_client.post(
        "/api/meetings/schedule",
        json={
            "title": "Too many people",
            "scheduled_at": future,
            "duration_minutes": 30,
            "attendees": [f"person{i}@example.com" for i in range(51)],
        },
    )
    assert response.status_code == 422


def test_update_meeting_rejects_oversized_attendee_list(auth_client):
    meeting = _schedule(auth_client, title="x")
    response = auth_client.patch(
        f"/api/meetings/{meeting['id']}",
        json={"attendees": [f"person{i}@example.com" for i in range(51)]},
    )
    assert response.status_code == 422


# --- GET /api/meetings/history -----------------------------------------------


def test_history_requires_login(client):
    response = client.get("/api/meetings/history")
    assert response.status_code == 401


def test_history_returns_past_and_cancelled_meetings(auth_client):
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    future = datetime.now(timezone.utc) + timedelta(days=1)
    past_meeting = _schedule(auth_client, title="Past", scheduled_at=past)
    future_meeting = _schedule(auth_client, title="Future", scheduled_at=future)
    cancelled = _schedule(auth_client, title="Cancelled", scheduled_at=future)
    auth_client.post(f"/api/meetings/{cancelled['id']}/cancel")

    response = auth_client.get("/api/meetings/history")
    assert response.status_code == 200
    payload = response.json()
    ids = [m["id"] for m in payload["meetings"]]
    assert past_meeting["id"] in ids
    assert cancelled["id"] in ids
    assert future_meeting["id"] not in ids
    assert "has_more" in payload


def test_history_search_query_param(auth_client):
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    match = _schedule(auth_client, title="Roadmap Review", scheduled_at=past)
    other = _schedule(auth_client, title="Daily Standup", scheduled_at=past)

    response = auth_client.get("/api/meetings/history", params={"search": "roadmap"})
    assert response.status_code == 200
    ids = [m["id"] for m in response.json()["meetings"]]
    assert match["id"] in ids
    assert other["id"] not in ids


def test_history_status_query_param(auth_client):
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    future = datetime.now(timezone.utc) + timedelta(days=1)
    kept = _schedule(auth_client, title="Kept", scheduled_at=past)
    # cancel_meeting rejects a meeting that has already started, so this one
    # is cancelled while still in the future.
    cancelled = _schedule(auth_client, title="Dropped", scheduled_at=future)
    auth_client.post(f"/api/meetings/{cancelled['id']}/cancel")

    response = auth_client.get("/api/meetings/history", params={"status": "cancelled"})
    ids = [m["id"] for m in response.json()["meetings"]]
    assert cancelled["id"] in ids
    assert kept["id"] not in ids


def test_history_rejects_invalid_status(auth_client):
    response = auth_client.get("/api/meetings/history", params={"status": "bogus"})
    assert response.status_code == 422


def test_history_pagination_has_more(auth_client):
    base = datetime.now(timezone.utc) - timedelta(hours=1)
    for i in range(3):
        _schedule(auth_client, title=f"Past {i}", scheduled_at=base - timedelta(minutes=i))

    first_page = auth_client.get("/api/meetings/history", params={"limit": 2, "offset": 0})
    assert first_page.status_code == 200
    first_payload = first_page.json()
    assert len(first_payload["meetings"]) == 2
    assert first_payload["has_more"] is True

    second_page = auth_client.get("/api/meetings/history", params={"limit": 2, "offset": 2})
    second_payload = second_page.json()
    assert len(second_payload["meetings"]) == 1
    assert second_payload["has_more"] is False


def test_upcoming_list_has_more_flag(auth_client):
    future = datetime.now(timezone.utc) + timedelta(days=1)
    for i in range(3):
        _schedule(auth_client, title=f"Upcoming {i}", scheduled_at=future + timedelta(minutes=i))

    response = auth_client.get("/api/meetings/upcoming", params={"limit": 2})
    payload = response.json()
    assert len(payload["meetings"]) == 2
    assert payload["has_more"] is True


# --- POST /api/meetings/check-conflicts --------------------------------------


def test_check_conflicts_requires_login(client):
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = client.post(
        "/api/meetings/check-conflicts",
        json={"scheduled_at": future, "duration_minutes": 30},
    )
    assert response.status_code == 401


def test_check_conflicts_true_positive(auth_client):
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=3)
    existing = _schedule(auth_client, title="Existing", scheduled_at=start, duration_minutes=60)

    overlap_start = (start + timedelta(minutes=30)).isoformat()
    response = auth_client.post(
        "/api/meetings/check-conflicts",
        json={"scheduled_at": overlap_start, "duration_minutes": 30},
    )
    assert response.status_code == 200
    conflicts = response.json()["conflicts"]
    assert any(c["id"] == existing["id"] for c in conflicts)


def test_check_conflicts_true_negative_for_non_overlapping_time(auth_client):
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=3)
    _schedule(auth_client, title="Existing", scheduled_at=start, duration_minutes=30)

    non_overlapping = (start + timedelta(hours=5)).isoformat()
    response = auth_client.post(
        "/api/meetings/check-conflicts",
        json={"scheduled_at": non_overlapping, "duration_minutes": 30},
    )
    assert response.status_code == 200
    assert response.json()["conflicts"] == []


def test_check_conflicts_excludes_meeting_being_edited(auth_client):
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=3)
    meeting = _schedule(auth_client, title="Self", scheduled_at=start, duration_minutes=60)

    response = auth_client.post(
        "/api/meetings/check-conflicts",
        json={
            "scheduled_at": start.isoformat(),
            "duration_minutes": 60,
            "exclude_meeting_id": meeting["id"],
        },
    )
    assert response.status_code == 200
    assert response.json()["conflicts"] == []


def test_scheduling_overlapping_meeting_is_not_blocked(auth_client):
    """A conflict is informational only - scheduling a second, overlapping
    meeting must still succeed."""
    start = datetime.now(timezone.utc) + timedelta(days=1, hours=3)
    _schedule(auth_client, title="First", scheduled_at=start, duration_minutes=60)

    overlap_start = (start + timedelta(minutes=15)).isoformat()
    response = auth_client.post(
        "/api/meetings/schedule",
        json={"title": "Second", "scheduled_at": overlap_start, "duration_minutes": 30, "attendees": []},
    )
    assert response.status_code == 200


def test_updating_meeting_into_a_conflict_is_not_blocked(auth_client):
    start = datetime.now(timezone.utc) + timedelta(days=2)
    _schedule(auth_client, title="First", scheduled_at=start, duration_minutes=60)
    second = _schedule(auth_client, title="Second", scheduled_at=start + timedelta(hours=3), duration_minutes=30)

    response = auth_client.patch(
        f"/api/meetings/{second['id']}",
        json={"scheduled_at": (start + timedelta(minutes=10)).isoformat()},
    )
    assert response.status_code == 200
