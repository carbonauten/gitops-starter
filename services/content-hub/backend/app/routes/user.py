from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit_service import log_audit
from ..auth import get_session, set_session
from ..config import get_settings
from ..database import EntraGroupRoleMapping, UserAccount, get_db
from ..dependencies import get_current_user, require_employee_manager
from ..entra_group_service import (
    create_group_mapping,
    delete_group_mapping,
    list_group_mappings,
    mapping_to_dict,
)
from ..i18n import normalize_language, translate
from ..roles import ALL_ROLES
from ..invite_service import (
    create_invite,
    list_invites,
    queue_invite_email,
    resend_invite,
    revoke_invite,
)
from ..user_service import (
    PERMISSION_FLAG_FIELDS,
    create_user_account,
    enrich_user_session,
    list_users,
    update_user_active,
    update_user_department,
    update_user_password,
    forbid_granting_unowned_flags,
    update_user_permission_flag,
    update_user_role,
    users_to_sessions,
)

router = APIRouter(prefix="/api/user", tags=["user"])

# URL-facing slugs for each delegable admin-permission flag, mapped to the
# UserAccount column/roles.py helper they control.
PERMISSION_FLAG_SLUGS: dict[str, str] = {
    "shop-access": "can_manage_shop",
    "cert-approval": "can_approve_certificates",
    "article-approval": "can_approve_articles",
    "employee-management": "can_manage_employees",
    "m365-management": "can_manage_m365",
    "mail-server-management": "can_manage_mail_server",
    "imap-management": "can_manage_imap",
    "device-management": "can_manage_devices",
    "audit-log-access": "can_view_audit_log",
}


class LanguageUpdate(BaseModel):
    language: str = Field(..., description="de, en, or zh-CN")


class RoleUpdate(BaseModel):
    role: str = Field(..., description="it_master, editor, engineering, or viewer")


class ActiveUpdate(BaseModel):
    is_active: bool


class DepartmentUpdate(BaseModel):
    department_id: Optional[str] = None


class UserCreate(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    name: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=8, max_length=200)
    role: str = Field(..., description="it_master, editor, engineering, or viewer")
    department_id: Optional[str] = None
    can_manage_shop: bool = False
    can_approve_certificates: bool = False
    can_approve_articles: bool = False
    can_manage_employees: bool = False
    can_manage_m365: bool = False
    can_manage_mail_server: bool = False
    can_manage_imap: bool = False
    can_manage_devices: bool = False
    can_view_audit_log: bool = False


class PasswordUpdate(BaseModel):
    password: str = Field(..., min_length=8, max_length=200)


class PermissionFlagUpdate(BaseModel):
    enabled: bool


class InviteCreate(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    role: str = Field(..., description="it_master, editor, engineering, or viewer")
    department_id: Optional[str] = None


class GroupMappingCreate(BaseModel):
    entra_group_id: str = Field(..., min_length=1, max_length=100)
    entra_group_name: str = Field(default="", max_length=200)
    role: str = Field(..., description="it_master, editor, engineering, or viewer")


@router.patch("/language")
def update_language(
    payload: LanguageUpdate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    session_user: dict = Depends(get_current_user),
) -> dict:
    language = normalize_language(payload.language)
    if language not in get_settings().supported_languages:
        raise HTTPException(status_code=400, detail="invalid_language")

    user = db.get(UserAccount, session_user["db_id"])
    if not user:
        raise HTTPException(status_code=404, detail="not_found")
    user.language = language
    db.commit()
    db.refresh(user)

    updated = enrich_user_session(db, user)
    session = get_session(request) or {}
    session["user"] = updated
    set_session(response, session)

    return {
        "user": updated,
        "message": translate("messages.language_updated", language),
    }


@router.get("/users")
def get_users(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_employee_manager),
) -> dict:
    users = list_users(db)
    return {"users": users_to_sessions(db, users)}


@router.post("/users")
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=422, detail="validation")
    if payload.role == "it_master" and admin.get("role") != "it_master":
        raise HTTPException(status_code=403, detail="forbidden")
    payload_data = payload.model_dump()
    permission_flags = {field: payload_data[field] for field in PERMISSION_FLAG_FIELDS}
    forbid_granting_unowned_flags(admin, permission_flags)
    user = create_user_account(
        db,
        email=payload.email,
        name=payload.name,
        password=payload.password,
        role=payload.role,
        department_id=payload.department_id,
        permission_flags=permission_flags,
    )
    log_audit(
        db,
        entity_type="user",
        entity_id=user.id,
        action="created",
        actor=admin,
        details={"email": user.email, "role": user.role},
    )
    return {"user": enrich_user_session(db, user)}


@router.patch("/users/{user_id}/role")
def set_user_role(
    user_id: str,
    payload: RoleUpdate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=422, detail="validation")
    previous = db.get(UserAccount, user_id)
    previous_role = previous.role if previous else None
    user = update_user_role(db, user_id, payload.role, actor_role=admin.get("role") or "")
    log_audit(
        db,
        entity_type="user",
        entity_id=user.id,
        action="role_changed",
        actor=admin,
        details={"email": user.email, "from_role": previous_role, "to_role": user.role},
    )
    return {"user": enrich_user_session(db, user)}


@router.patch("/users/{user_id}/permissions/{flag}")
def set_user_permission_flag(
    user_id: str,
    flag: str,
    payload: PermissionFlagUpdate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    field = PERMISSION_FLAG_SLUGS.get(flag)
    if not field:
        raise HTTPException(status_code=404, detail="not_found")
    previous = db.get(UserAccount, user_id)
    previous_flag = getattr(previous, field, None) if previous else None
    user = update_user_permission_flag(db, user_id, field, payload.enabled, actor=admin)
    log_audit(
        db,
        entity_type="user",
        entity_id=user.id,
        action="permission_changed",
        actor=admin,
        details={"email": user.email, "flag": flag, "from": previous_flag, "to": getattr(user, field)},
    )
    return {"user": enrich_user_session(db, user)}


@router.patch("/users/{user_id}/active")
def set_user_active(
    user_id: str,
    payload: ActiveUpdate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    previous = db.get(UserAccount, user_id)
    previous_active = previous.is_active if previous else None
    user = update_user_active(db, user_id, payload.is_active, actor_role=admin.get("role") or "")
    log_audit(
        db,
        entity_type="user",
        entity_id=user.id,
        action="active_changed",
        actor=admin,
        details={"email": user.email, "from": previous_active, "to": user.is_active},
    )
    return {"user": enrich_user_session(db, user)}


@router.patch("/users/{user_id}/department")
def set_user_department(
    user_id: str,
    payload: DepartmentUpdate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    previous = db.get(UserAccount, user_id)
    previous_department = previous.department_id if previous else None
    user = update_user_department(db, user_id, payload.department_id, actor_role=admin.get("role") or "")
    log_audit(
        db,
        entity_type="user",
        entity_id=user.id,
        action="department_changed",
        actor=admin,
        details={"email": user.email, "from": previous_department, "to": user.department_id},
    )
    return {"user": enrich_user_session(db, user)}


@router.patch("/users/{user_id}/password")
def set_user_password(
    user_id: str,
    payload: PasswordUpdate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    user = update_user_password(db, user_id, payload.password, actor_role=admin.get("role") or "")
    log_audit(
        db,
        entity_type="user",
        entity_id=user.id,
        action="password_reset",
        actor=admin,
        details={"email": user.email},
    )
    return {"user": enrich_user_session(db, user)}


@router.get("/invites")
def get_invites(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_employee_manager),
) -> dict:
    return {"invites": list_invites(db)}


@router.post("/invites")
def send_invite(
    payload: InviteCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=422, detail="validation")
    if payload.role == "it_master" and admin.get("role") != "it_master":
        raise HTTPException(status_code=403, detail="forbidden")
    invite = create_invite(
        db,
        email=payload.email,
        role=payload.role,
        department_id=payload.department_id,
        invited_by_id=admin["db_id"],
        invited_by_name=admin["name"],
    )
    if invite.get("email_pending"):
        background_tasks.add_task(
            queue_invite_email,
            to_email=invite["email"],
            invite_url=invite["invite_url"],
            role=invite["role"],
            invited_by_name=admin["name"],
        )
    return {"invite": invite}


@router.post("/invites/{invite_id}/resend")
def resend_user_invite(
    invite_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    invite = resend_invite(db, invite_id)
    if invite.get("email_pending"):
        background_tasks.add_task(
            queue_invite_email,
            to_email=invite["email"],
            invite_url=invite["invite_url"],
            role=invite["role"],
            invited_by_name=admin["name"],
        )
    return {"invite": invite}


@router.delete("/invites/{invite_id}")
def delete_invite(
    invite_id: str,
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_employee_manager),
) -> Response:
    revoke_invite(db, invite_id)
    return Response(status_code=204)


@router.get("/group-mappings")
def get_group_mappings(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_employee_manager),
) -> dict:
    return {"mappings": list_group_mappings(db)}


@router.post("/group-mappings")
def create_group_mapping_route(
    payload: GroupMappingCreate,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> dict:
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=422, detail="validation")
    if payload.role == "it_master" and admin.get("role") != "it_master":
        raise HTTPException(status_code=403, detail="forbidden")
    mapping = create_group_mapping(
        db,
        entra_group_id=payload.entra_group_id,
        entra_group_name=payload.entra_group_name,
        role=payload.role,
    )
    log_audit(
        db,
        entity_type="entra_group_mapping",
        entity_id=mapping.id,
        action="create",
        actor=admin,
        details={"entra_group_id": mapping.entra_group_id, "role": mapping.role},
    )
    return {"mapping": mapping_to_dict(mapping)}


@router.delete("/group-mappings/{mapping_id}")
def delete_group_mapping_route(
    mapping_id: str,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_employee_manager),
) -> Response:
    mapping = db.get(EntraGroupRoleMapping, mapping_id)
    if not mapping:
        raise HTTPException(status_code=404, detail="not_found")
    if mapping.role == "it_master" and admin.get("role") != "it_master":
        raise HTTPException(status_code=403, detail="forbidden")
    delete_group_mapping(db, mapping_id)
    log_audit(
        db,
        entity_type="entra_group_mapping",
        entity_id=mapping_id,
        action="delete",
        actor=admin,
        details={},
    )
    return Response(status_code=204)
