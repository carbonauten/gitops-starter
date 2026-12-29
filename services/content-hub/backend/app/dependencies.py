from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .database import get_db
from .roles import (
    ADMIN_ROLES,
    EDIT_ROLES,
    can_approve_certificate_renewal,
    can_approve_content,
    can_manage_devices,
    can_manage_employees,
    can_manage_imap,
    can_manage_m365,
    can_manage_mail_server,
    can_manage_shop,
    can_manage_wordpress,
    can_view_audit_log,
)
from .user_service import enrich_user_session, get_user_by_entra_id, sync_master_role_from_env


def _session_user(request: Request) -> dict[str, Any]:
    from .auth import get_session

    session = get_session(request)
    if not session or "user" not in session:
        raise HTTPException(status_code=401, detail="unauthorized")
    return session["user"]


def get_current_user(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    session_user = _session_user(request)
    entra_id = session_user.get("id")
    if not entra_id:
        raise HTTPException(status_code=401, detail="unauthorized")

    user = get_user_by_entra_id(db, entra_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="unauthorized")
    user = sync_master_role_from_env(db, user)
    return enrich_user_session(db, user)


def require_editor(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") not in EDIT_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_it_master(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") not in ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_approver(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_approve_content(user.get("role") or "", user.get("can_approve_articles")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_cert_approver(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_approve_certificate_renewal(user.get("role") or "", user.get("can_approve_certificates")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_shop_access(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_shop(user.get("role") or "", user.get("can_manage_shop")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_shop_editor(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") not in EDIT_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    if not can_manage_shop(user.get("role") or "", user.get("can_manage_shop")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_wordpress_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_wordpress(user.get("role") or ""):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_employee_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_employees(user.get("role") or "", user.get("can_manage_employees")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_m365_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_m365(user.get("role") or "", user.get("can_manage_m365")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_m365_or_employee_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    role = user.get("role") or ""
    if can_manage_m365(role, user.get("can_manage_m365")) or can_manage_employees(
        role, user.get("can_manage_employees")
    ):
        return user
    raise HTTPException(status_code=403, detail="forbidden")


def require_mail_server_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_mail_server(user.get("role") or "", user.get("can_manage_mail_server")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_imap_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_imap(user.get("role") or "", user.get("can_manage_imap")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_device_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_manage_devices(user.get("role") or "", user.get("can_manage_devices")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user


def require_audit_viewer(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not can_view_audit_log(user.get("role") or "", user.get("can_view_audit_log")):
        raise HTTPException(status_code=403, detail="forbidden")
    return user
