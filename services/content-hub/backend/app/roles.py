from __future__ import annotations

ROLE_IT_MASTER = "it_master"
ROLE_EDITOR = "editor"
ROLE_ENGINEER = "engineering"
ROLE_VIEWER = "viewer"

ALL_ROLES = (ROLE_IT_MASTER, ROLE_EDITOR, ROLE_ENGINEER, ROLE_VIEWER)
EDIT_ROLES = (ROLE_IT_MASTER, ROLE_EDITOR, ROLE_ENGINEER)
ADMIN_ROLES = (ROLE_IT_MASTER,)
# WordPress site management (STRATO automation): IT-Master only.
WORDPRESS_ROLES = (ROLE_IT_MASTER,)

ARTICLE_STATUSES = ("draft", "review", "rejected", "scheduled", "published")
EDITABLE_ARTICLE_STATUSES = ("draft", "rejected")


def can_edit(role: str) -> bool:
    return role in EDIT_ROLES


def _role_or_flag(role: str, flag: bool | None) -> bool:
    """IT masters always; others need the matching per-user admin flag."""
    if role == ROLE_IT_MASTER:
        return True
    return bool(flag)


def can_approve_content(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_approve_certificate_renewal(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_shop(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_employees(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_m365(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_mail_server(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_imap(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_devices(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_view_audit_log(role: str, flag: bool | None = None) -> bool:
    return _role_or_flag(role, flag)


def can_manage_wordpress(role: str) -> bool:
    return role in WORDPRESS_ROLES
