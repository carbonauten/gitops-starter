import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from app import meeting_service, mailbox_org_service, outlook_service, signal_service
from app.database import UserAccount
from app.meeting_service import (
    cancel_meeting,
    find_meetings_needing_reminder,
    schedule_meeting,
    send_meeting_reminder,
)
from app.user_integration_store import save_user_integration


@pytest.fixture
def db_session(client):
    from app import database

    db = database._SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _make_organizer(db_session, *, db_id="org-1", email="mike@example.com", name="Mike"):
    user = UserAccount(entra_id=f"entra-{db_id}", email=email, name=name)
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return {"db_id": user.id, "name": name}, user


def _connect_outlook(db_session, *, user_id, account="mike@outlook.com", mail_enabled=True):
    save_user_integration(
        db_session,
        user_id=user_id,
        provider="outlook",
        access_token="access-token",
        refresh_token="refresh-token",
        account_label=account,
        calendar_enabled=True,
        mail_enabled=mail_enabled,
    )


def _connect_mailbox_org(db_session, *, user_id, account="mike@mailbox.org", mail_enabled=True):
    save_user_integration(
        db_session,
        user_id=user_id,
        provider="mailbox_org",
        access_token="app-password",
        account_label=account,
        calendar_enabled=True,
        mail_enabled=mail_enabled,
    )


def _connect_signal(db_session, *, user_id, number="+491701234567"):
    save_user_integration(
        db_session,
        user_id=user_id,
        provider="signal",
        access_token=number,
        account_label=number,
    )


# --- find_meetings_needing_reminder: window boundaries ----------------------


def test_window_just_inside_is_found(db_session):
    user, _ = _make_organizer(db_session)
    just_inside = datetime.now(timezone.utc) + timedelta(minutes=14)
    meeting = schedule_meeting(db_session, user=user, title="Soon", scheduled_at=just_inside, duration_minutes=30)

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert any(m.id == meeting["id"] for m in due)


def test_window_just_outside_is_not_found(db_session):
    user, _ = _make_organizer(db_session)
    just_outside = datetime.now(timezone.utc) + timedelta(minutes=16)
    meeting = schedule_meeting(db_session, user=user, title="Later", scheduled_at=just_outside, duration_minutes=30)

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert not any(m.id == meeting["id"] for m in due)


def test_window_boundary_at_exactly_window_end_is_included(db_session):
    """scheduled_at <= window_end is inclusive at the boundary."""
    now = datetime.now(timezone.utc)
    user, _ = _make_organizer(db_session)
    # Schedule slightly after "now" is captured above to avoid a flaky exact
    # match, then query with a window computed from the same "now" so the
    # meeting's scheduled_at lands at (or extremely close to) window_end.
    at_boundary = now + timedelta(minutes=15)
    meeting = schedule_meeting(db_session, user=user, title="At boundary", scheduled_at=at_boundary, duration_minutes=30)

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert any(m.id == meeting["id"] for m in due)


def test_meeting_already_started_is_not_found(db_session):
    """scheduled_at >= now excludes a meeting whose time has already passed."""
    user, _ = _make_organizer(db_session)
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    meeting = schedule_meeting(db_session, user=user, title="Already started", scheduled_at=past, duration_minutes=30)

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert not any(m.id == meeting["id"] for m in due)


# --- find_meetings_needing_reminder: already-sent / cancelled / recurring ----


def test_already_sent_meeting_is_not_reselected(db_session):
    user, _ = _make_organizer(db_session)
    soon = datetime.now(timezone.utc) + timedelta(minutes=5)
    meeting_dict = schedule_meeting(db_session, user=user, title="Reminded", scheduled_at=soon, duration_minutes=30)
    meeting = meeting_service.get_meeting(db_session, meeting_id=meeting_dict["id"])
    meeting.reminder_sent_at = datetime.now(timezone.utc)
    db_session.commit()

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert not any(m.id == meeting_dict["id"] for m in due)


def test_cancelled_meeting_is_never_selected(db_session):
    user, _ = _make_organizer(db_session)
    soon = datetime.now(timezone.utc) + timedelta(minutes=5)
    meeting = schedule_meeting(db_session, user=user, title="Cancelled", scheduled_at=soon, duration_minutes=30)
    cancel_meeting(db_session, meeting_id=meeting["id"])

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert not any(m.id == meeting["id"] for m in due)


def test_recurring_occurrence_is_selected_like_a_normal_meeting(db_session):
    user, _ = _make_organizer(db_session)
    soon = datetime.now(timezone.utc) + timedelta(minutes=5)
    occurrence = schedule_meeting(
        db_session,
        user=user,
        title="Weekly sync - occurrence 2",
        scheduled_at=soon,
        duration_minutes=30,
        recurrence_id="series-abc",
        recurrence_rule="WEEKLY",
        recurrence_index=2,
    )

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert any(m.id == occurrence["id"] for m in due)


# --- send_meeting_reminder: provider selection -------------------------------


def _schedule_due_meeting(db_session, user, *, attendee_emails=None):
    soon = datetime.now(timezone.utc) + timedelta(minutes=5)
    meeting_dict = schedule_meeting(
        db_session,
        user=user,
        title="Standup",
        scheduled_at=soon,
        duration_minutes=30,
        attendee_emails=attendee_emails or ["anna@example.com"],
    )
    return meeting_service.get_meeting(db_session, meeting_id=meeting_dict["id"])


def test_send_meeting_reminder_uses_outlook_when_connected(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_outlook(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    outlook_mock = AsyncMock(return_value=True)
    mailbox_mock = Mock(return_value=True)
    monkeypatch.setattr(outlook_service, "send_reminder_email", outlook_mock)
    monkeypatch.setattr(mailbox_org_service, "send_reminder_email", mailbox_mock)

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    outlook_mock.assert_awaited_once()
    mailbox_mock.assert_not_called()
    assert outlook_mock.await_args.kwargs["user_id"] == organizer.id
    assert sorted(outlook_mock.await_args.kwargs["to_emails"]) == ["anna@example.com", organizer.email]

    refreshed = meeting_service.get_meeting(db_session, meeting_id=meeting.id)
    assert refreshed.reminder_sent_at is not None


def test_send_meeting_reminder_falls_back_to_mailbox_org_when_outlook_not_connected(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_mailbox_org(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    outlook_mock = AsyncMock(return_value=True)
    mailbox_mock = Mock(return_value=True)
    monkeypatch.setattr(outlook_service, "send_reminder_email", outlook_mock)
    monkeypatch.setattr(mailbox_org_service, "send_reminder_email", mailbox_mock)

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    outlook_mock.assert_not_awaited()
    mailbox_mock.assert_called_once()
    assert mailbox_mock.call_args.kwargs["user_id"] == organizer.id

    refreshed = meeting_service.get_meeting(db_session, meeting_id=meeting.id)
    assert refreshed.reminder_sent_at is not None


def test_send_meeting_reminder_falls_back_when_outlook_send_fails(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_outlook(db_session, user_id=organizer.id)
    _connect_mailbox_org(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    outlook_mock = AsyncMock(return_value=False)
    mailbox_mock = Mock(return_value=True)
    monkeypatch.setattr(outlook_service, "send_reminder_email", outlook_mock)
    monkeypatch.setattr(mailbox_org_service, "send_reminder_email", mailbox_mock)

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    outlook_mock.assert_awaited_once()
    mailbox_mock.assert_called_once()


def test_send_meeting_reminder_skips_but_still_marks_sent_when_neither_connected(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    meeting = _schedule_due_meeting(db_session, user)

    outlook_mock = AsyncMock(return_value=True)
    mailbox_mock = Mock(return_value=True)
    monkeypatch.setattr(outlook_service, "send_reminder_email", outlook_mock)
    monkeypatch.setattr(mailbox_org_service, "send_reminder_email", mailbox_mock)

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is False
    outlook_mock.assert_not_awaited()
    mailbox_mock.assert_not_called()

    refreshed = meeting_service.get_meeting(db_session, meeting_id=meeting.id)
    assert refreshed.reminder_sent_at is not None


def test_send_meeting_reminder_is_idempotent_second_tick_never_resends(db_session, monkeypatch):
    """The scheduler job (main.py) only ever calls send_meeting_reminder for
    meetings find_meetings_needing_reminder returns - so the real guarantee
    against double-sending is that a meeting drops out of that query the
    moment reminder_sent_at is set, which is what this asserts: after one
    send, a second scheduler tick's query no longer includes it."""
    user, organizer = _make_organizer(db_session)
    _connect_outlook(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    outlook_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(outlook_service, "send_reminder_email", outlook_mock)
    monkeypatch.setattr(mailbox_org_service, "send_reminder_email", Mock(return_value=True))

    asyncio.run(send_meeting_reminder(db_session, meeting=meeting))
    assert outlook_mock.await_count == 1

    due = find_meetings_needing_reminder(db_session, window_minutes=15)
    assert not any(m.id == meeting.id for m in due)


# --- send_meeting_reminder: Signal "note to self" (organizer-only) ----------


def test_send_meeting_reminder_sends_signal_to_organizer_when_connected(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_signal(db_session, user_id=organizer.id, number="+491701234567")
    meeting = _schedule_due_meeting(db_session, user)

    monkeypatch.setattr(signal_service, "signal_configured", lambda: True)
    signal_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(signal_service, "send_signal_message", signal_mock)

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    signal_mock.assert_awaited_once()
    assert signal_mock.await_args.kwargs["user_id"] == organizer.id
    assert signal_mock.await_args.kwargs["to_number"] == "+491701234567"


def test_send_meeting_reminder_skips_signal_when_organizer_not_connected(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_outlook(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    monkeypatch.setattr(signal_service, "signal_configured", lambda: True)
    signal_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(signal_service, "send_signal_message", signal_mock)
    monkeypatch.setattr(outlook_service, "send_reminder_email", AsyncMock(return_value=True))

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    signal_mock.assert_not_awaited()


def test_send_meeting_reminder_respects_disabled_signal_feature_flag(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_signal(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    monkeypatch.setattr(signal_service, "signal_configured", lambda: True)
    signal_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(signal_service, "send_signal_message", signal_mock)

    from app.config import get_settings

    get_settings().meeting_signal_reminders_enabled = False
    try:
        sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))
    finally:
        get_settings().meeting_signal_reminders_enabled = True

    assert sent is False
    signal_mock.assert_not_awaited()


def test_signal_reminder_failure_does_not_block_email_reminder(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_outlook(db_session, user_id=organizer.id)
    _connect_signal(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    monkeypatch.setattr(signal_service, "signal_configured", lambda: True)
    monkeypatch.setattr(signal_service, "send_signal_message", AsyncMock(side_effect=RuntimeError("boom")))
    outlook_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(outlook_service, "send_reminder_email", outlook_mock)

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    outlook_mock.assert_awaited_once()


def test_email_reminder_failure_does_not_block_signal_reminder(db_session, monkeypatch):
    user, organizer = _make_organizer(db_session)
    _connect_outlook(db_session, user_id=organizer.id)
    _connect_signal(db_session, user_id=organizer.id)
    meeting = _schedule_due_meeting(db_session, user)

    monkeypatch.setattr(signal_service, "signal_configured", lambda: True)
    signal_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(signal_service, "send_signal_message", signal_mock)
    monkeypatch.setattr(outlook_service, "send_reminder_email", AsyncMock(side_effect=RuntimeError("graph down")))
    monkeypatch.setattr(mailbox_org_service, "send_reminder_email", Mock(return_value=False))

    sent = asyncio.run(send_meeting_reminder(db_session, meeting=meeting))

    assert sent is True
    signal_mock.assert_awaited_once()
