from __future__ import annotations

from typing import Any

from .roles import ROLE_IT_MASTER

# Shared info@ mailboxes are for Christoph and Torsten only. Match the
# local-part so both carbonauten.com and elphen.ag logins count.
INFO_MAILBOX_USERS = frozenset({"christoph.hiemer", "torsten.becker"})


def mailbox_local_part(address: str) -> str:
    return (address or "").strip().lower().split("@", 1)[0]


def is_info_mailbox(username: str) -> bool:
    return mailbox_local_part(username) == "info"


def user_can_see_info_mailboxes(user_email: str) -> bool:
    return mailbox_local_part(user_email) in INFO_MAILBOX_USERS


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
    """Daily mail use: own addresses, plus info@ for Christoph and Torsten.

    IT-Masters keep API access to every connected mailbox so they can still
    administer addresses such as noreply@ and info@. The default inbox UI
    still hides other people's mailboxes until an IT-Master opens
    Weitere Postfächer.
    """
    if (user.get("role") or "") == ROLE_IT_MASTER:
        return True
    email = str(user.get("email") or "")
    if is_own_mailbox(email, username):
        return True
    return is_info_mailbox(username) and user_can_see_info_mailboxes(email)


def user_can_manage_mailboxes(user: dict[str, Any]) -> bool:
    return (user.get("role") or "") == ROLE_IT_MASTER
