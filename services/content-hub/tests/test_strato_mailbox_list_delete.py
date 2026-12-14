from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from app.strato_automation_service import (
    STEP_UNEXPECTED,
    StratoAutomationError,
    delete_mailbox_via_automation,
    list_mailboxes_via_automation,
)

# Route-level tests (mocking the service functions), following the exact
# pattern established by tests/test_strato_automation.py and
# tests/test_wordpress.py for this fragile browser automation: patch the
# service layer and assert on the route's status codes/audit behavior,
# rather than driving a real or fake browser through the HTTP layer.


def test_list_mailboxes_requires_config_first(it_auth_client):
    # No patching here - the real service function's "not configured" check
    # runs before any Playwright import, exercising the real code path
    # without needing a browser.
    response = it_auth_client.get("/api/strato-automation/mailboxes")
    assert response.status_code == 400


def test_editor_cannot_list_mailboxes(auth_client):
    response = auth_client.get("/api/strato-automation/mailboxes")
    assert response.status_code == 403


def test_list_mailboxes_success(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    async def _fake_list(*args, **kwargs):
        return {
            "status": "listed",
            "mailboxes": [{"email": "sales@carbonauten.com", "raw_columns": ["sales@carbonauten.com", "500 MB"]}],
        }

    with patch("app.routes.strato_automation.list_mailboxes_via_automation", side_effect=_fake_list):
        response = it_auth_client.get("/api/strato-automation/mailboxes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["mailboxes"][0]["email"] == "sales@carbonauten.com"

    it_auth_client.delete("/api/strato-automation/config")


def test_list_mailboxes_surfaces_captcha_required(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    async def _fake_list(*args, **kwargs):
        return {"status": "captcha_required", "session_id": "list-session", "captcha_image_base64": "ZmFrZQ=="}

    with patch("app.routes.strato_automation.list_mailboxes_via_automation", side_effect=_fake_list):
        response = it_auth_client.get("/api/strato-automation/mailboxes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "captcha_required"
    assert payload["session_id"] == "list-session"

    it_auth_client.delete("/api/strato-automation/config")


def test_list_mailboxes_surfaces_automation_error_with_screenshot(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    async def _fake_list(*args, **kwargs):
        raise StratoAutomationError("strato_automation_list_failed", "ZmFrZS1zY3JlZW5zaG90")

    with patch("app.routes.strato_automation.list_mailboxes_via_automation", side_effect=_fake_list):
        response = it_auth_client.get("/api/strato-automation/mailboxes")
    assert response.status_code == 502
    payload = response.json()
    assert payload["code"] == "strato_automation_list_failed"
    assert payload["screenshot_base64"] == "ZmFrZS1zY3JlZW5zaG90"

    it_auth_client.delete("/api/strato-automation/config")


def test_resume_list_mailboxes_with_captcha_success(it_auth_client):
    async def _fake_resume(session_id, captcha_code):
        assert session_id == "list-session"
        assert captcha_code == "0802"
        return {"status": "listed", "mailboxes": [{"email": "sales@carbonauten.com"}]}

    with patch("app.routes.strato_automation.resume_list_mailboxes_via_automation", side_effect=_fake_resume):
        response = it_auth_client.post(
            "/api/strato-automation/mailboxes/captcha",
            json={"session_id": "list-session", "captcha_code": "0802"},
        )
    assert response.status_code == 200
    assert response.json()["mailboxes"][0]["email"] == "sales@carbonauten.com"


def test_list_mailboxes_wraps_browser_launch_failure():
    # Regression-style test mirroring test_create_mailbox_wraps_browser_launch_failure:
    # a failure launching/setting up the browser itself must still come out
    # as a StratoAutomationError, not an unhandled exception.
    class FakeChromium:
        @staticmethod
        async def launch(headless=True):
            raise RuntimeError("Executable doesn't exist (simulated)")

    class FakePlaywright:
        chromium = FakeChromium()

        async def stop(self):
            pass

    class FakePlaywrightStarter:
        async def start(self):
            return FakePlaywright()

    def fake_async_playwright():
        return FakePlaywrightStarter()

    from app.database import PlatformStratoSettings, _SessionLocal
    from app.user_integration_store import encrypt_secret

    db = _SessionLocal()
    try:
        row = PlatformStratoSettings(id="default", customer_number="74845696", password_enc=encrypt_secret("x"))
        db.merge(row)
        db.commit()

        with patch("playwright.async_api.async_playwright", fake_async_playwright):
            with pytest.raises(StratoAutomationError) as exc_info:
                asyncio.run(list_mailboxes_via_automation(db))
        assert exc_info.value.code == STEP_UNEXPECTED
    finally:
        row = db.get(PlatformStratoSettings, "default")
        if row:
            db.delete(row)
            db.commit()
        db.close()


# --- Delete mailbox: destructive, so every test below is mock-based only -
# nothing here ever drives a real or fake browser through an actual delete
# click, consistent with the task's constraint that this flow must never be
# executed, only written and unit-tested at the boundary.


def test_delete_mailbox_requires_confirm_true(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    # Missing `confirm` entirely.
    response = it_auth_client.post(
        "/api/strato-automation/mailboxes/delete",
        json={"email_address": "sales@carbonauten.com"},
    )
    assert response.status_code == 400

    # Explicit confirm: false.
    response = it_auth_client.post(
        "/api/strato-automation/mailboxes/delete",
        json={"email_address": "sales@carbonauten.com", "confirm": False},
    )
    assert response.status_code == 400

    it_auth_client.delete("/api/strato-automation/config")


def test_delete_mailbox_confirm_check_is_server_side_not_just_a_route_guard(it_auth_client):
    # Defense-in-depth: delete_mailbox_via_automation() itself must also
    # reject confirm=False, not only the route - so a future caller that
    # forgets the route-level check still can't run this destructively.
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )
    from fastapi import HTTPException

    from app.database import _SessionLocal

    db = _SessionLocal()
    try:
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                delete_mailbox_via_automation(db, email_address="sales@carbonauten.com", confirm=False)
            )
        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "confirm_required"
    finally:
        db.close()
        it_auth_client.delete("/api/strato-automation/config")


def test_delete_mailbox_requires_config_first(it_auth_client):
    response = it_auth_client.post(
        "/api/strato-automation/mailboxes/delete",
        json={"email_address": "sales@carbonauten.com", "confirm": True},
    )
    assert response.status_code == 400


def test_editor_cannot_delete_mailbox(auth_client):
    response = auth_client.post(
        "/api/strato-automation/mailboxes/delete",
        json={"email_address": "sales@carbonauten.com", "confirm": True},
    )
    assert response.status_code == 403


def test_delete_mailbox_success(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    async def _fake_delete(*args, **kwargs):
        assert kwargs["confirm"] is True
        return {"status": "deleted", "email_address": "sales@carbonauten.com"}

    with patch("app.routes.strato_automation.delete_mailbox_via_automation", side_effect=_fake_delete):
        response = it_auth_client.post(
            "/api/strato-automation/mailboxes/delete",
            json={"email_address": "sales@carbonauten.com", "confirm": True},
        )
    assert response.status_code == 200
    assert response.json()["status"] == "deleted"

    it_auth_client.delete("/api/strato-automation/config")


def test_delete_mailbox_surfaces_captcha_required(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    async def _fake_delete(*args, **kwargs):
        return {"status": "captcha_required", "session_id": "delete-session", "captcha_image_base64": "ZmFrZQ=="}

    with patch("app.routes.strato_automation.delete_mailbox_via_automation", side_effect=_fake_delete):
        response = it_auth_client.post(
            "/api/strato-automation/mailboxes/delete",
            json={"email_address": "sales@carbonauten.com", "confirm": True},
        )
    assert response.status_code == 200
    assert response.json()["status"] == "captcha_required"

    it_auth_client.delete("/api/strato-automation/config")


def test_delete_mailbox_surfaces_automation_error_with_screenshot(it_auth_client):
    it_auth_client.put(
        "/api/strato-automation/config",
        json={"customer_number": "74845696", "password": "test-strato-password"},
    )

    async def _fake_delete(*args, **kwargs):
        raise StratoAutomationError("strato_automation_delete_failed", "ZmFrZS1zY3JlZW5zaG90")

    with patch("app.routes.strato_automation.delete_mailbox_via_automation", side_effect=_fake_delete):
        response = it_auth_client.post(
            "/api/strato-automation/mailboxes/delete",
            json={"email_address": "sales@carbonauten.com", "confirm": True},
        )
    assert response.status_code == 502
    payload = response.json()
    assert payload["code"] == "strato_automation_delete_failed"
    assert payload["screenshot_base64"] == "ZmFrZS1zY3JlZW5zaG90"

    it_auth_client.delete("/api/strato-automation/config")


def test_resume_delete_mailbox_with_captcha_success(it_auth_client):
    async def _fake_resume(session_id, captcha_code):
        assert session_id == "delete-session"
        assert captcha_code == "0802"
        return {"status": "deleted", "email_address": "sales@carbonauten.com"}

    with patch("app.routes.strato_automation.resume_delete_mailbox_via_automation", side_effect=_fake_resume):
        response = it_auth_client.post(
            "/api/strato-automation/mailboxes/delete/captcha",
            json={"session_id": "delete-session", "captcha_code": "0802"},
        )
    assert response.status_code == 200
    assert response.json()["status"] == "deleted"


def test_editor_cannot_resume_delete_mailbox_captcha(auth_client):
    response = auth_client.post(
        "/api/strato-automation/mailboxes/delete/captcha",
        json={"session_id": "delete-session", "captcha_code": "0802"},
    )
    assert response.status_code == 403
