from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .database import FileAsset, FileVersion
from .storage import overwrite_upload

MAX_VERSIONS_PER_FILE = 50


def _next_version_number(db: Session, file_id: str) -> int:
    current = db.scalar(select(func.max(FileVersion.version_number)).where(FileVersion.file_id == file_id))
    return int(current or 0) + 1


def record_file_version(
    db: Session,
    *,
    file_asset: FileAsset,
    content: bytes,
    changed_by_id: str = "",
    changed_by_name: str = "",
) -> FileVersion:
    """Snapshots `content` (the state about to be overwritten) as a new
    version of `file_asset`. Call this with the file's CURRENT content
    before writing the new content - not after."""
    version = FileVersion(
        file_id=file_asset.id,
        version_number=_next_version_number(db, file_asset.id),
        content=content,
        size_bytes=len(content),
        original_name=file_asset.original_name,
        content_type=file_asset.content_type,
        changed_by_id=changed_by_id,
        changed_by_name=changed_by_name,
    )
    db.add(version)
    db.commit()
    _prune_old_versions(db, file_asset.id)
    return version


def _prune_old_versions(db: Session, file_id: str) -> None:
    excess = db.scalars(
        select(FileVersion)
        .where(FileVersion.file_id == file_id)
        .order_by(FileVersion.version_number.desc())
        .offset(MAX_VERSIONS_PER_FILE)
    ).all()
    if not excess:
        return
    for version in excess:
        db.delete(version)
    db.commit()


def file_version_to_dict(version: FileVersion) -> dict[str, Any]:
    return {
        "id": version.id,
        "file_id": version.file_id,
        "version_number": version.version_number,
        "size_bytes": version.size_bytes,
        "original_name": version.original_name,
        "content_type": version.content_type,
        "changed_by_id": version.changed_by_id,
        "changed_by_name": version.changed_by_name,
        "created_at": version.created_at.isoformat(),
    }


def list_file_versions(db: Session, *, file_id: str, limit: int = 50) -> list[dict[str, Any]]:
    versions = db.scalars(
        select(FileVersion)
        .where(FileVersion.file_id == file_id)
        .order_by(FileVersion.version_number.desc())
        .limit(min(limit, 200))
    ).all()
    return [file_version_to_dict(version) for version in versions]


def _get_version_or_404(db: Session, *, file_id: str, version_id: str) -> FileVersion:
    version = db.get(FileVersion, version_id)
    if not version or version.file_id != file_id:
        raise HTTPException(status_code=404, detail="not_found")
    return version


def get_file_version_content(db: Session, *, file_id: str, version_id: str) -> FileVersion:
    return _get_version_or_404(db, file_id=file_id, version_id=version_id)


def restore_file_version(
    db: Session,
    *,
    file_asset: FileAsset,
    version_id: str,
    current_content: bytes,
    changed_by_id: str = "",
    changed_by_name: str = "",
) -> dict[str, Any]:
    """Restores `file_asset` to an older version's content. The file's
    current content is kept by first recording it as a new version, exactly
    like a normal save would - so restoring is itself undoable."""
    version = _get_version_or_404(db, file_id=file_asset.id, version_id=version_id)
    record_file_version(
        db,
        file_asset=file_asset,
        content=current_content,
        changed_by_id=changed_by_id,
        changed_by_name=changed_by_name,
    )
    if file_asset.storage_path == "db://postgres":
        file_asset.content = version.content
    else:
        overwrite_upload(file_asset.storage_path, version.content)
    file_asset.size_bytes = len(version.content)
    db.add(file_asset)
    db.commit()
    return {"ok": True, "file_id": file_asset.id, "restored_version": version.version_number}
