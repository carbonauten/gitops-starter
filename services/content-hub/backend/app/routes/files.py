from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from ..audit_service import log_audit
from ..config import get_settings
from ..database import FileAsset, get_db
from ..dependencies import get_current_user, require_editor, require_it_master
from ..embedding_service import delete_embedding, queue_reembed
from ..file_folder_service import (
    build_folder_tree,
    create_folder,
    folder_path,
    get_folder,
    resolve_upload_folder,
)
from ..file_version_service import get_file_version_content, list_file_versions, restore_file_version
from ..graph_files_service import browse_onedrive, browse_sharepoint
from ..office_embed_service import create_office_session, parse_preview_token
from ..outlook_service import outlook_status
from ..schemas import FileResponse as FileSchema
from ..sharepoint_import_service import import_sharepoint_item_as_file_asset
from ..storage import delete_upload, read_upload, save_upload

router = APIRouter(prefix="/api/files", tags=["files"])

FileTypeFilter = Literal["document", "image", "pdf", "spreadsheet", "archive", "other"]
FileSortField = Literal["name", "date", "size", "uploader"]
SortOrder = Literal["asc", "desc"]
BrowseScope = Literal["all", "folder"]

# Non-overlapping extension/MIME groupings used by the `file_type` filter.
# `pdf` is its own bucket and intentionally excluded from `document` so a
# file never gets double-counted across two categories.
_FILE_TYPE_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "image": (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp"),
    "spreadsheet": (".xlsx", ".xls", ".csv", ".ods"),
    "archive": (".zip", ".rar", ".7z", ".tar", ".gz"),
    "document": (".doc", ".docx", ".odt", ".txt", ".rtf"),
}
_FILE_TYPE_MIME_PREFIXES: dict[str, tuple[str, ...]] = {
    "pdf": ("application/pdf",),
    "image": ("image/",),
    "spreadsheet": (
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml",
        "application/vnd.oasis.opendocument.spreadsheet",
        "text/csv",
    ),
    "archive": (
        "application/zip",
        "application/x-zip-compressed",
        "application/x-rar",
        "application/x-7z-compressed",
        "application/x-tar",
        "application/gzip",
        "application/x-gzip",
    ),
    "document": (
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml",
        "application/vnd.oasis.opendocument.text",
        "application/rtf",
        "text/plain",
    ),
}

_SORT_COLUMNS = {
    "name": FileAsset.original_name,
    "date": FileAsset.created_at,
    "size": FileAsset.size_bytes,
    "uploader": FileAsset.uploaded_by_name,
}


def _file_type_condition(file_type: str):
    """Build the SQLAlchemy condition matching a `file_type` filter bucket.

    `other` means "doesn't match any of the known buckets" - the inverse of
    every other bucket's condition combined.
    """
    known_conditions = []
    for extensions in _FILE_TYPE_EXTENSIONS.values():
        known_conditions.extend(FileAsset.original_name.ilike(f"%{ext}") for ext in extensions)
    for prefixes in _FILE_TYPE_MIME_PREFIXES.values():
        known_conditions.extend(FileAsset.content_type.ilike(f"{prefix}%") for prefix in prefixes)

    if file_type == "other":
        return ~or_(*known_conditions)

    extensions = _FILE_TYPE_EXTENSIONS.get(file_type, ())
    prefixes = _FILE_TYPE_MIME_PREFIXES.get(file_type, ())
    conditions = [FileAsset.original_name.ilike(f"%{ext}") for ext in extensions]
    conditions.extend(FileAsset.content_type.ilike(f"{prefix}%") for prefix in prefixes)
    return or_(*conditions)


class FolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    slug: str = Field(..., min_length=1, max_length=100)
    parent_id: Optional[str] = None


class SharePointFileImportBody(BaseModel):
    item_id: str = Field(..., min_length=1, max_length=200)
    folder: str = Field(default="certificates", max_length=200)


def _to_response(file_asset: FileAsset) -> FileSchema:
    return FileSchema(
        id=file_asset.id,
        original_name=file_asset.original_name,
        content_type=file_asset.content_type,
        size_bytes=file_asset.size_bytes,
        folder=file_asset.folder,
        folder_id=file_asset.folder_id,
        uploaded_by_id=file_asset.uploaded_by_id,
        uploaded_by_name=file_asset.uploaded_by_name,
        created_at=file_asset.created_at,
    )


def _platform_browse(
    db: Session,
    *,
    folder_id: str | None,
    q: str | None,
    file_type: str | None = None,
    uploaded_by: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str = "date",
    order: str = "desc",
    scope: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> dict:
    current_folder = None
    if folder_id:
        current_folder = get_folder(db, folder_id)

    conditions = []
    if folder_id:
        # Always constrain to the folder being navigated - that's basic
        # folder browsing, not the search/filter feature, so it applies no
        # matter what `scope` is set to.
        conditions.append(FileAsset.folder_id == folder_id)
    elif scope == "folder":
        # At the root there's no concrete "current folder" id to reuse, so
        # "only search in this folder" means "only top-level files" here.
        conditions.append(FileAsset.folder_id.is_(None))
    if q:
        pattern = f"%{q.strip()}%"
        conditions.append(or_(FileAsset.original_name.ilike(pattern), FileAsset.folder.ilike(pattern)))
    if file_type:
        conditions.append(_file_type_condition(file_type))
    if uploaded_by:
        conditions.append(FileAsset.uploaded_by_name.ilike(f"%{uploaded_by.strip()}%"))
    if date_from:
        conditions.append(FileAsset.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        # Inclusive of the whole `date_to` day.
        upper_bound = datetime.combine(date_to, time.min, tzinfo=timezone.utc) + timedelta(days=1)
        conditions.append(FileAsset.created_at < upper_bound)

    base_stmt = select(FileAsset)
    for condition in conditions:
        base_stmt = base_stmt.where(condition)

    total = db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0

    sort_column = _SORT_COLUMNS.get(sort, FileAsset.created_at)
    order_fn = asc if order == "asc" else desc
    stmt = base_stmt.order_by(order_fn(sort_column)).offset(max(offset, 0)).limit(max(limit, 0))

    files = db.scalars(stmt).all()
    has_more = offset + len(files) < total
    tree = build_folder_tree(db)

    def find_children(nodes: list[dict], target_id: str | None) -> list[dict]:
        if not target_id:
            return nodes
        for node in nodes:
            if node["id"] == target_id:
                return node.get("children", [])
            child_result = find_children(node.get("children", []), target_id)
            if child_result:
                return child_result
        return []

    folders = find_children(tree, folder_id) if folder_id else tree
    breadcrumbs = [{"id": "root", "name": "Plattform"}]
    if current_folder:
        breadcrumbs.append({"id": current_folder.id, "name": current_folder.name})

    return {
        "source": "platform",
        "current_item_id": folder_id or "root",
        "parent_item_id": current_folder.parent_id if current_folder else None,
        "breadcrumbs": breadcrumbs,
        "folders": [
            {
                "id": folder["id"],
                "name": folder["name"],
                "source": "platform",
                "path": folder["path"],
            }
            for folder in folders
        ],
        "files": [_to_response(file_asset).model_dump() for file_asset in files],
        "folder_tree": tree,
        "mock": False,
        "total": total,
        "has_more": has_more,
        "limit": limit,
        "offset": offset,
    }


@router.get("/sources")
def list_sources(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    settings = get_settings()
    outlook = outlook_status(db, user_id=user.get("db_id", ""))
    onedrive_connected = bool(outlook.get("connected"))
    onedrive_live = onedrive_connected or (
        settings.graph_publish_configured and not settings.files_browse_mock_mode
    )
    return {
        "sources": [
            {
                "id": "platform",
                "label": "platform",
                "configured": True,
                "mock": False,
            },
            {
                "id": "sharepoint",
                "label": "sharepoint",
                "configured": settings.sharepoint_configured,
                "mock": settings.files_browse_mock_mode or not settings.sharepoint_configured,
            },
            {
                "id": "onedrive",
                "label": "onedrive",
                "configured": onedrive_live,
                "mock": not onedrive_live,
                "outlook_connected": onedrive_connected,
                "oauth_available": bool(outlook.get("oauth_available")),
            },
        ]
    }


@router.get("/folders/tree")
def folder_tree(
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
) -> dict:
    return {"folders": build_folder_tree(db)}


@router.post("/folders", status_code=201)
def create_folder_route(
    payload: FolderCreate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_editor),
) -> dict:
    folder = create_folder(
        db,
        name=payload.name,
        slug=payload.slug,
        parent_id=payload.parent_id,
    )
    return {"folder": folder}


@router.get("/browse")
async def browse_files(
    source: Literal["platform", "sharepoint", "onedrive"] = Query(default="platform"),
    item_id: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    file_type: Optional[FileTypeFilter] = Query(default=None),
    uploaded_by: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    sort: FileSortField = Query(default="date"),
    order: SortOrder = Query(default="desc"),
    scope: BrowseScope = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    if source == "platform":
        folder_id = None if not item_id or item_id == "root" else item_id
        return _platform_browse(
            db,
            folder_id=folder_id,
            q=q,
            file_type=file_type,
            uploaded_by=uploaded_by,
            date_from=date_from,
            date_to=date_to,
            sort=sort,
            order=order,
            scope=scope,
            limit=limit,
            offset=offset,
        )
    if source == "sharepoint":
        return await browse_sharepoint(item_id)
    return await browse_onedrive(
        user.get("email", ""),
        item_id,
        db=db,
        user_id=user.get("db_id", ""),
    )


@router.post("/import-from-sharepoint", status_code=201)
async def import_file_from_sharepoint(
    payload: SharePointFileImportBody,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: dict = Depends(require_editor),
) -> dict:
    file_asset, downloaded = await import_sharepoint_item_as_file_asset(
        db,
        item_id=payload.item_id,
        user=user,
        folder=payload.folder or "certificates",
        background_tasks=background_tasks,
    )
    return {
        "file": _to_response(file_asset),
        "source": {
            "provider": "sharepoint",
            "item_id": downloaded["item_id"],
            "web_url": downloaded.get("web_url") or "",
            "mock": bool(downloaded.get("mock")),
        },
    }


@router.get("")
def list_files(
    q: Optional[str] = Query(default=None),
    folder: Optional[str] = Query(default=None),
    folder_id: Optional[str] = Query(default=None),
    file_type: Optional[FileTypeFilter] = Query(default=None),
    uploaded_by: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    sort: FileSortField = Query(default="date"),
    order: SortOrder = Query(default="desc"),
    scope: BrowseScope = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
) -> dict:
    browse = _platform_browse(
        db,
        folder_id=folder_id,
        q=q,
        file_type=file_type,
        uploaded_by=uploaded_by,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        order=order,
        scope=scope,
        limit=limit,
        offset=offset,
    )
    if folder and not folder_id:
        browse["files"] = [
            file
            for file in browse["files"]
            if file.get("folder") == folder
        ]
    return {
        "files": browse["files"],
        "folders": sorted(db.scalars(select(FileAsset.folder).distinct()).all()),
        "folder_tree": browse.get("folder_tree", []),
        "total": browse.get("total"),
        "has_more": browse.get("has_more"),
    }


@router.get("/office/session")
async def office_session(
    source: Literal["platform", "sharepoint", "onedrive"] = Query(...),
    item_id: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    session = await create_office_session(db, source=source, item_id=item_id, user=user)
    return {"session": session}


@router.get("/public-preview")
def public_file_preview(
    token: str = Query(..., min_length=10),
    db: Session = Depends(get_db),
):
    """Unauthenticated short-lived download for Office Online Viewer."""
    payload = parse_preview_token(token)
    file_asset = db.get(FileAsset, payload["file_id"])
    if not file_asset:
        raise HTTPException(status_code=404, detail="not_found")
    if file_asset.content is not None:
        return StreamingResponse(
            iter([file_asset.content]),
            media_type=file_asset.content_type,
            headers={
                "Content-Disposition": f'inline; filename="{file_asset.original_name}"',
                "Cache-Control": "private, max-age=60",
            },
        )
    if file_asset.storage_path.startswith("oss://"):
        content = read_upload(file_asset.storage_path)
        return StreamingResponse(
            iter([content]),
            media_type=file_asset.content_type,
            headers={
                "Content-Disposition": f'inline; filename="{file_asset.original_name}"',
                "Cache-Control": "private, max-age=60",
            },
        )
    path = Path(file_asset.storage_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    return FileResponse(
        path,
        media_type=file_asset.content_type,
        filename=file_asset.original_name,
        content_disposition_type="inline",
    )


@router.post("/upload", status_code=201)
async def upload_file(
    background_tasks: BackgroundTasks,
    upload: UploadFile = File(...),
    folder: str = Form(default="general"),
    folder_id: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    user: dict = Depends(require_editor),
) -> dict:
    settings = get_settings()
    content = await upload.read()
    if not content:
        raise HTTPException(status_code=400, detail="empty_file")
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=400, detail="file_too_large")

    target_folder = resolve_upload_folder(db, folder_id=folder_id, folder_slug=folder)
    original_name = Path(upload.filename or "upload.bin").name
    stored_name, storage_path, _ = save_upload(content, original_name)

    file_asset = FileAsset(
        original_name=original_name,
        stored_name=stored_name,
        content_type=upload.content_type or "application/octet-stream",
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
    return {"file": _to_response(file_asset)}


@router.post("/upload-master", status_code=201)
async def upload_master_documents(
    background_tasks: BackgroundTasks,
    uploads: list[UploadFile] = File(...),
    folder: str = Form(default="general"),
    folder_id: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    user: dict = Depends(require_it_master),
) -> dict:
    """IT-Master-only multi-file upload. Content is stored directly in Postgres
    (the `content` column) rather than local disk/OSS - see FileAsset.content."""
    settings = get_settings()
    target_folder = resolve_upload_folder(db, folder_id=folder_id, folder_slug=folder)
    created: list[FileAsset] = []
    for upload in uploads:
        content = await upload.read()
        if not content:
            raise HTTPException(status_code=400, detail="empty_file")
        if len(content) > settings.max_upload_bytes:
            raise HTTPException(status_code=400, detail="file_too_large")

        original_name = Path(upload.filename or "upload.bin").name
        stored_name = f"{uuid4().hex}{Path(original_name).suffix.lower()}"

        file_asset = FileAsset(
            original_name=original_name,
            stored_name=stored_name,
            content_type=upload.content_type or "application/octet-stream",
            size_bytes=len(content),
            folder=folder_path(target_folder),
            folder_id=target_folder.id,
            storage_path="db://postgres",
            content=content,
            uploaded_by_id=user["id"],
            uploaded_by_name=user["name"],
        )
        db.add(file_asset)
        created.append(file_asset)

    db.commit()
    for file_asset in created:
        db.refresh(file_asset)
        queue_reembed(background_tasks, entity_type="file", entity_id=file_asset.id)
    return {"files": [_to_response(file_asset) for file_asset in created]}


@router.get("/{file_id}")
def get_file_metadata(
    file_id: str,
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
) -> dict:
    file_asset = db.get(FileAsset, file_id)
    if not file_asset:
        raise HTTPException(status_code=404, detail="not_found")
    return {"file": _to_response(file_asset)}


@router.get("/{file_id}/download")
def download_file(
    file_id: str,
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
):
    file_asset = db.get(FileAsset, file_id)
    if not file_asset:
        raise HTTPException(status_code=404, detail="not_found")
    if file_asset.content is not None:
        return StreamingResponse(
            iter([file_asset.content]),
            media_type=file_asset.content_type,
            headers={"Content-Disposition": f'attachment; filename="{file_asset.original_name}"'},
        )
    if file_asset.storage_path.startswith("oss://"):
        content = read_upload(file_asset.storage_path)
        return StreamingResponse(
            iter([content]),
            media_type=file_asset.content_type,
            headers={"Content-Disposition": f'attachment; filename="{file_asset.original_name}"'},
        )
    path = Path(file_asset.storage_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    return FileResponse(
        path,
        media_type=file_asset.content_type,
        filename=file_asset.original_name,
    )


def _read_current_content(file_asset: FileAsset) -> bytes:
    if file_asset.storage_path == "db://postgres":
        return file_asset.content or b""
    return read_upload(file_asset.storage_path)


@router.get("/{file_id}/versions")
def list_file_version_history(
    file_id: str,
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
) -> dict:
    if not db.get(FileAsset, file_id):
        raise HTTPException(status_code=404, detail="not_found")
    return {"versions": list_file_versions(db, file_id=file_id)}


@router.get("/{file_id}/versions/{version_id}/download")
def download_file_version(
    file_id: str,
    version_id: str,
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
):
    if not db.get(FileAsset, file_id):
        raise HTTPException(status_code=404, detail="not_found")
    version = get_file_version_content(db, file_id=file_id, version_id=version_id)
    return StreamingResponse(
        iter([version.content]),
        media_type=version.content_type,
        headers={"Content-Disposition": f'attachment; filename="{version.original_name}"'},
    )


@router.post("/{file_id}/versions/{version_id}/restore")
def restore_file_version_route(
    file_id: str,
    version_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_editor),
) -> dict:
    file_asset = db.get(FileAsset, file_id)
    if not file_asset:
        raise HTTPException(status_code=404, detail="not_found")
    result = restore_file_version(
        db,
        file_asset=file_asset,
        version_id=version_id,
        current_content=_read_current_content(file_asset),
        changed_by_id=user.get("db_id") or user.get("id", ""),
        changed_by_name=user.get("name", ""),
    )
    log_audit(
        db,
        entity_type="file",
        entity_id=file_id,
        action="restore_version",
        actor=user,
        details={"restored_version": result["restored_version"]},
    )
    return result


@router.delete("/{file_id}", status_code=204)
def delete_file(
    file_id: str,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_editor),
):
    file_asset = db.get(FileAsset, file_id)
    if not file_asset:
        raise HTTPException(status_code=404, detail="not_found")
    if file_asset.content is None:
        delete_upload(file_asset.storage_path)
    db.delete(file_asset)
    db.commit()
    delete_embedding(db, entity_type="file", entity_id=file_id)
    return Response(status_code=204)
