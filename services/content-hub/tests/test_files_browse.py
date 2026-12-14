from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def db_session():
    from app import database

    db = database._SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _make_file(
    db,
    *,
    original_name: str,
    content_type: str = "application/octet-stream",
    size_bytes: int = 10,
    folder: str = "general",
    folder_id: str | None = None,
    uploaded_by_name: str = "Alice Smith",
    uploaded_by_id: str = "user-1",
    created_at: datetime | None = None,
):
    from app.database import FileAsset

    file_asset = FileAsset(
        original_name=original_name,
        stored_name=f"stored-{original_name}",
        content_type=content_type,
        size_bytes=size_bytes,
        folder=folder,
        folder_id=folder_id,
        storage_path="db://postgres",
        content=b"x" * size_bytes,
        uploaded_by_id=uploaded_by_id,
        uploaded_by_name=uploaded_by_name,
    )
    db.add(file_asset)
    db.commit()
    db.refresh(file_asset)
    if created_at is not None:
        file_asset.created_at = created_at
        db.add(file_asset)
        db.commit()
        db.refresh(file_asset)
    return file_asset


def _general_folder_id(auth_client) -> str:
    folders = auth_client.get("/api/files/folders/tree").json()["folders"]
    return next(folder["id"] for folder in folders if folder["slug"] == "general")


def test_file_folder_tree(auth_client):
    response = auth_client.get("/api/files/folders/tree")
    assert response.status_code == 200
    folders = response.json()["folders"]
    assert len(folders) >= 3
    assert any(folder["slug"] == "general" for folder in folders)


def test_browse_platform(auth_client):
    response = auth_client.get("/api/files/browse", params={"source": "platform"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "platform"
    assert "folders" in payload
    assert "files" in payload


def test_browse_sharepoint_mock(auth_client):
    response = auth_client.get("/api/files/browse", params={"source": "sharepoint"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "sharepoint"
    assert payload["mock"] is True
    assert len(payload["folders"]) >= 1


def test_browse_onedrive_mock(auth_client):
    response = auth_client.get("/api/files/browse", params={"source": "onedrive"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "onedrive"
    assert payload["mock"] is True
    assert any(folder["id"] == "od-documents" for folder in payload["folders"])


def test_browse_onedrive_mock_folder_navigates(auth_client):
    response = auth_client.get(
        "/api/files/browse",
        params={"source": "onedrive", "item_id": "od-documents"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["current_item_id"] == "od-documents"
    assert payload["parent_item_id"] == "root"
    assert len(payload["files"]) >= 1
    assert payload["files"][0]["original_name"]
    assert payload["files"][0]["web_url"].startswith("https://")


def test_file_sources(auth_client):
    response = auth_client.get("/api/files/sources")
    assert response.status_code == 200
    sources = {entry["id"]: entry for entry in response.json()["sources"]}
    assert set(sources) == {"platform", "sharepoint", "onedrive"}
    assert sources["onedrive"]["mock"] is True
    assert sources["onedrive"]["outlook_connected"] is False


def test_browse_platform_default_is_backward_compatible(auth_client, db_session):
    """Omitting every new filter/sort/pagination param must behave exactly
    like the old, filter-less `/api/files/browse` endpoint - same `files`
    content, just with the new (additive) response keys present."""
    _make_file(db_session, original_name="report.pdf", content_type="application/pdf")

    response = auth_client.get("/api/files/browse", params={"source": "platform"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "platform"
    assert len(payload["files"]) == 1
    # New, additive fields.
    assert payload["total"] == 1
    assert payload["has_more"] is False
    assert payload["limit"] == 50
    assert payload["offset"] == 0


def test_file_type_filter_pdf_and_image(auth_client, db_session):
    _make_file(db_session, original_name="contract.pdf", content_type="application/pdf")
    _make_file(db_session, original_name="photo.png", content_type="image/png")
    _make_file(db_session, original_name="notes.doc", content_type="application/msword")

    pdf_response = auth_client.get("/api/files/browse", params={"source": "platform", "file_type": "pdf"})
    assert [f["original_name"] for f in pdf_response.json()["files"]] == ["contract.pdf"]

    image_response = auth_client.get("/api/files/browse", params={"source": "platform", "file_type": "image"})
    assert [f["original_name"] for f in image_response.json()["files"]] == ["photo.png"]


def test_file_type_filter_other_excludes_known_types(auth_client, db_session):
    _make_file(db_session, original_name="contract.pdf", content_type="application/pdf")
    _make_file(db_session, original_name="mystery.xyz", content_type="application/octet-stream")

    response = auth_client.get("/api/files/browse", params={"source": "platform", "file_type": "other"})
    assert [f["original_name"] for f in response.json()["files"]] == ["mystery.xyz"]


def test_uploaded_by_filter(auth_client, db_session):
    _make_file(db_session, original_name="a.txt", uploaded_by_name="Alice Smith")
    _make_file(db_session, original_name="b.txt", uploaded_by_name="Bob Jones")

    response = auth_client.get("/api/files/browse", params={"source": "platform", "uploaded_by": "alice"})
    assert [f["original_name"] for f in response.json()["files"]] == ["a.txt"]


def test_date_range_filter(auth_client, db_session):
    now = datetime.now(timezone.utc)
    _make_file(db_session, original_name="old.txt", created_at=now - timedelta(days=10))
    _make_file(db_session, original_name="recent.txt", created_at=now - timedelta(days=1))

    today = now.date().isoformat()
    from_param = (now - timedelta(days=3)).date().isoformat()
    response = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "date_from": from_param, "date_to": today},
    )
    assert [f["original_name"] for f in response.json()["files"]] == ["recent.txt"]


def test_date_range_filter_is_inclusive_of_boundary_day(auth_client, db_session):
    now = datetime.now(timezone.utc)
    _make_file(db_session, original_name="today.txt", created_at=now)

    today = now.date().isoformat()
    response = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "date_from": today, "date_to": today},
    )
    assert [f["original_name"] for f in response.json()["files"]] == ["today.txt"]


def test_filters_combined(auth_client, db_session):
    _make_file(
        db_session,
        original_name="alice-contract.pdf",
        content_type="application/pdf",
        uploaded_by_name="Alice Smith",
    )
    _make_file(
        db_session,
        original_name="alice-notes.doc",
        content_type="application/msword",
        uploaded_by_name="Alice Smith",
    )
    _make_file(
        db_session,
        original_name="bob-contract.pdf",
        content_type="application/pdf",
        uploaded_by_name="Bob Jones",
    )

    response = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "file_type": "pdf", "uploaded_by": "Alice"},
    )
    assert [f["original_name"] for f in response.json()["files"]] == ["alice-contract.pdf"]


def test_sort_by_name_ascending(auth_client, db_session):
    _make_file(db_session, original_name="zebra.txt")
    _make_file(db_session, original_name="apple.txt")
    _make_file(db_session, original_name="mango.txt")

    response = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "sort": "name", "order": "asc"},
    )
    names = [f["original_name"] for f in response.json()["files"]]
    assert names == ["apple.txt", "mango.txt", "zebra.txt"]


def test_sort_by_size_descending(auth_client, db_session):
    _make_file(db_session, original_name="small.bin", size_bytes=10)
    _make_file(db_session, original_name="big.bin", size_bytes=1000)
    _make_file(db_session, original_name="medium.bin", size_bytes=100)

    response = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "sort": "size", "order": "desc"},
    )
    names = [f["original_name"] for f in response.json()["files"]]
    assert names == ["big.bin", "medium.bin", "small.bin"]


def test_pagination_limit_offset_and_has_more(auth_client, db_session):
    now = datetime.now(timezone.utc)
    for index in range(5):
        _make_file(
            db_session,
            original_name=f"file-{index}.txt",
            created_at=now - timedelta(minutes=index),
        )

    first_page = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "limit": 2, "offset": 0, "sort": "name", "order": "asc"},
    ).json()
    assert [f["original_name"] for f in first_page["files"]] == ["file-0.txt", "file-1.txt"]
    assert first_page["total"] == 5
    assert first_page["has_more"] is True

    last_page = auth_client.get(
        "/api/files/browse",
        params={"source": "platform", "limit": 2, "offset": 4, "sort": "name", "order": "asc"},
    ).json()
    assert [f["original_name"] for f in last_page["files"]] == ["file-4.txt"]
    assert last_page["total"] == 5
    assert last_page["has_more"] is False


def test_scope_folder_restricts_root_browse_to_top_level_files(auth_client, db_session):
    general_folder_id = _general_folder_id(auth_client)
    _make_file(db_session, original_name="top-level.txt", folder_id=None)
    _make_file(db_session, original_name="in-general.txt", folder_id=general_folder_id)

    all_scope = auth_client.get("/api/files/browse", params={"source": "platform", "scope": "all"}).json()
    assert {f["original_name"] for f in all_scope["files"]} == {"top-level.txt", "in-general.txt"}

    folder_scope = auth_client.get("/api/files/browse", params={"source": "platform", "scope": "folder"}).json()
    assert {f["original_name"] for f in folder_scope["files"]} == {"top-level.txt"}


def test_navigating_into_a_folder_restricts_files_regardless_of_scope(auth_client, db_session):
    general_folder_id = _general_folder_id(auth_client)
    _make_file(db_session, original_name="top-level.txt", folder_id=None)
    _make_file(db_session, original_name="in-general.txt", folder_id=general_folder_id)

    for scope in ("all", "folder"):
        response = auth_client.get(
            "/api/files/browse",
            params={"source": "platform", "item_id": general_folder_id, "scope": scope},
        ).json()
        assert [f["original_name"] for f in response["files"]] == ["in-general.txt"]


def test_list_files_endpoint_accepts_same_filters(auth_client, db_session):
    _make_file(db_session, original_name="contract.pdf", content_type="application/pdf")
    _make_file(db_session, original_name="photo.png", content_type="image/png")

    response = auth_client.get("/api/files", params={"file_type": "pdf"})
    assert response.status_code == 200
    payload = response.json()
    assert [f["original_name"] for f in payload["files"]] == ["contract.pdf"]
    assert payload["total"] == 1
    assert payload["has_more"] is False
