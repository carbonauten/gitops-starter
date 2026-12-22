from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import FileAsset, get_db
from ..dependencies import get_current_user, require_editor
from ..embedding_service import queue_reembed
from ..file_folder_service import folder_path, resolve_upload_folder
from ..libreoffice_service import TEMPLATES, build_blank_odf, libreoffice_status
from ..office_embed_service import create_platform_office_session
from ..storage import save_upload
from ..wopi_service import collabora_configured

router = APIRouter(prefix="/api/libreoffice", tags=["libreoffice"])


class NewLibreOfficeDocRequest(BaseModel):
    kind: Literal["writer", "calc", "impress"] = "writer"
    title: str = Field(default="", max_length=200)
    template: str = Field(default="blank", max_length=100)
    folder: str = Field(default="general", max_length=200)
    folder_id: Optional[str] = None
    open_editor: bool = True


@router.get("")
def get_libreoffice_info(_user: dict = Depends(get_current_user)) -> dict:
    return libreoffice_status()


@router.post("/documents", status_code=201)
def create_libreoffice_document(
    payload: NewLibreOfficeDocRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: dict = Depends(require_editor),
) -> dict:
    """Create a Writer/Calc/Impress file (blank or from a template) in platform storage (and optionally open Collabora)."""
    if payload.template not in TEMPLATES.get(payload.kind, {}):
        raise HTTPException(status_code=422, detail="validation")

    title = (payload.title or "").strip() or {
        "writer": "Neues Dokument",
        "calc": "Neue Tabelle",
        "impress": "Neue Präsentation",
    }[payload.kind]

    content, ext, content_type = build_blank_odf(payload.kind, title=title, template=payload.template)
    filename = f"{title}{ext}"
    # Avoid path separators in stored display name
    filename = Path(filename).name.replace("/", "-").replace("\\", "-")

    target_folder = resolve_upload_folder(db, folder_id=payload.folder_id, folder_slug=payload.folder)
    stored_name, storage_path, _ = save_upload(content, filename)

    file_asset = FileAsset(
        original_name=filename,
        stored_name=stored_name,
        content_type=content_type,
        size_bytes=len(content),
        folder=folder_path(target_folder),
        folder_id=target_folder.id,
        storage_path=storage_path,
        uploaded_by_id=user["id"],
        uploaded_by_name=user["name"],
    )
    db.add(file_asset)
    db.commit()
    db.refresh(file_asset)
    queue_reembed(background_tasks, entity_type="file", entity_id=file_asset.id)

    session = None
    if payload.open_editor and collabora_configured():
        session = create_platform_office_session(
            db,
            file_id=file_asset.id,
            user_id=str(user.get("id") or ""),
            user_name=str(user.get("name") or ""),
        )

    return {
        "file": {
            "id": file_asset.id,
            "original_name": file_asset.original_name,
            "content_type": file_asset.content_type,
            "size_bytes": file_asset.size_bytes,
            "folder": file_asset.folder,
            "folder_id": file_asset.folder_id,
            "created_at": file_asset.created_at.isoformat() if file_asset.created_at else None,
        },
        "session": session,
        "online_editing_available": collabora_configured(),
    }
