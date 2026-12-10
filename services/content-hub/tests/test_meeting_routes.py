from datetime import datetime, timedelta, timezone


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
