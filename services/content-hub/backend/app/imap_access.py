from __future__ import annotations

from typing import Any

from .roles import ROLE_IT_MASTER


def mailbox_local_part(address: str) -> str:
    return (address or "").strip().lower().split("@", 1)[0]


def is_info_mailbox(username: str) -> bool:
    return mailbox_local_part(username) == "info"


def is_own_mailbox(user_email: str, username: str) -> bool:
    user_local = mailbox_local_part(user_email)
    mailbox_local = mailbox_local_part(username)
    return bool(user_local) and user_local == mailbox_local


def mailbox_kind(user_email: str, username: str) -> str:
    if is_own_mailbox(user_email, username):
        return "own"
    if is_info_mailbox(username):
        return "info"
    return "other"


def user_can_use_mailbox(user: dict[str, Any], username: str) -> bool:
    """Daily mail use: own addresses plus shared info@ mailboxes.

    IT-Masters keep API access to every connected mailbox so they can still
    administer addresses such as noreply@. The default inbox UI still shows
    only own and info mailboxes until an IT-Master opens Weitere Postfächer.
    """
    if (user.get("role") or "") == ROLE_IT_MASTER:
        return True
    email = str(user.get("email") or "")
    return is_own_mailbox(email, username) or is_info_mailbox(username)


def user_can_manage_mailboxes(user: dict[str, Any]) -> bool:
    return (user.get("role") or "") == ROLE_IT_MASTER
