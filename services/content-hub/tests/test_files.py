from io import BytesIO


def test_upload_list_and_download_file(auth_client):
    payload = BytesIO(b"sample file content")
    upload = auth_client.post(
        "/api/files/upload",
        files={"upload": ("report.pdf", payload, "application/pdf")},
        data={"folder": "compliance"},
    )
    assert upload.status_code == 201
    file_id = upload.json()["file"]["id"]

    listing = auth_client.get("/api/files", params={"folder": "compliance"})
    assert listing.status_code == 200
    assert len(listing.json()["files"]) == 1
    assert "compliance" in listing.json()["folders"]

    download = auth_client.get(f"/api/files/{file_id}/download")
    assert download.status_code == 200
    assert download.content == b"sample file content"

    search = auth_client.get("/api/search", params={"q": "report"})
    assert search.status_code == 200
    assert any(item["type"] == "file" for item in search.json()["results"])


def test_delete_file(auth_client):
    payload = BytesIO(b"delete me")
    upload = auth_client.post(
        "/api/files/upload",
        files={"upload": ("delete.txt", payload, "text/plain")},
    )
    file_id = upload.json()["file"]["id"]
    delete = auth_client.delete(f"/api/files/{file_id}")
    assert delete.status_code == 204


def test_upload_master_requires_it_master(auth_client):
    """Editors (and other non-IT-Master roles) cannot use the master-documents upload."""
    payload = BytesIO(b"should be rejected")
    response = auth_client.post(
        "/api/files/upload-master",
        files={"uploads": ("blocked.txt", payload, "text/plain")},
    )
    assert response.status_code == 403


def test_upload_master_multiple_files_in_one_request(it_auth_client):
    upload = it_auth_client.post(
        "/api/files/upload-master",
        files=[
            ("uploads", ("a.txt", BytesIO(b"file a"), "text/plain")),
            ("uploads", ("b.txt", BytesIO(b"file b"), "text/plain")),
        ],
    )
    assert upload.status_code == 201
    files = upload.json()["files"]
    assert len(files) == 2
    assert {f["original_name"] for f in files} == {"a.txt", "b.txt"}

    for file_entry in files:
        download = it_auth_client.get(f"/api/files/{file_entry['id']}/download")
        assert download.status_code == 200
        assert download.content in (b"file a", b"file b")


def test_upload_master_stores_content_in_postgres(it_auth_client):
    from app.database import FileAsset, _SessionLocal

    payload = BytesIO(b"stored directly in postgres")
    upload = it_auth_client.post(
        "/api/files/upload-master",
        files={"uploads": ("db-stored.bin", payload, "application/octet-stream")},
    )
    file_id = upload.json()["files"][0]["id"]

    db = _SessionLocal()
    try:
        file_asset = db.get(FileAsset, file_id)
        assert file_asset.storage_path == "db://postgres"
        assert file_asset.content == b"stored directly in postgres"
    finally:
        db.close()

    # listing/download/delete are the same shared endpoints used for local/OSS
    # files - confirm they transparently handle Postgres-stored content too.
    download = it_auth_client.get(f"/api/files/{file_id}/download")
    assert download.status_code == 200
    assert download.content == b"stored directly in postgres"

    delete = it_auth_client.delete(f"/api/files/{file_id}")
    assert delete.status_code == 204


def test_file_versions_are_recorded_on_wopi_saves_and_listed(auth_client):
    from app.database import _SessionLocal
    from app.wopi_service import mint_wopi_token

    payload = BytesIO(b"first draft")
    upload = auth_client.post(
        "/api/files/upload",
        files={"upload": ("letter.docx", payload, "application/octet-stream")},
    )
    file_id = upload.json()["file"]["id"]

    token = mint_wopi_token(file_id, user_id="u1", user_name="Mike")
    auth_client.post(
        f"/wopi/files/{file_id}/contents",
        params={"access_token": token},
        content=b"second draft",
    )
    auth_client.post(
        f"/wopi/files/{file_id}/contents",
        params={"access_token": token},
        content=b"third draft",
    )

    listing = auth_client.get(f"/api/files/{file_id}/versions")
    assert listing.status_code == 200
    versions = listing.json()["versions"]
    assert [v["version_number"] for v in versions] == [2, 1]
    assert versions[0]["changed_by_name"] == "Mike"

    db = _SessionLocal()
    try:
        from app.database import FileAsset

        file_asset = db.get(FileAsset, file_id)
        assert file_asset.content is None or file_asset.size_bytes == len(b"third draft")
    finally:
        db.close()


def test_file_version_download_returns_superseded_content(auth_client):
    from app.wopi_service import mint_wopi_token

    upload = auth_client.post(
        "/api/files/upload",
        files={"upload": ("notes.txt", BytesIO(b"v1 text"), "text/plain")},
    )
    file_id = upload.json()["file"]["id"]
    token = mint_wopi_token(file_id, user_id="u1", user_name="Mike")
    auth_client.post(f"/wopi/files/{file_id}/contents", params={"access_token": token}, content=b"v2 text")

    versions = auth_client.get(f"/api/files/{file_id}/versions").json()["versions"]
    version_id = versions[0]["id"]

    download = auth_client.get(f"/api/files/{file_id}/versions/{version_id}/download")
    assert download.status_code == 200
    assert download.content == b"v1 text"


def test_restore_file_version_requires_editor(viewer_auth_client):
    from app.database import FileAsset, FileVersion, _SessionLocal
    from app.storage import save_upload

    db = _SessionLocal()
    try:
        stored_name, storage_path, _ = save_upload(b"v2 text", "notes.txt")
        file_asset = FileAsset(
            original_name="notes.txt",
            stored_name=stored_name,
            content_type="text/plain",
            size_bytes=len(b"v2 text"),
            storage_path=storage_path,
            uploaded_by_id="user-1",
            uploaded_by_name="Mike",
        )
        db.add(file_asset)
        db.commit()
        db.refresh(file_asset)

        version = FileVersion(
            file_id=file_asset.id,
            version_number=1,
            content=b"v1 text",
            size_bytes=len(b"v1 text"),
            original_name="notes.txt",
            content_type="text/plain",
        )
        db.add(version)
        db.commit()
        db.refresh(version)
        file_id, version_id = file_asset.id, version.id
    finally:
        db.close()

    blocked = viewer_auth_client.post(f"/api/files/{file_id}/versions/{version_id}/restore")
    assert blocked.status_code == 403


def test_restore_file_version_roundtrip(auth_client):
    from app.wopi_service import mint_wopi_token

    upload = auth_client.post(
        "/api/files/upload",
        files={"upload": ("notes.txt", BytesIO(b"v1 text"), "text/plain")},
    )
    file_id = upload.json()["file"]["id"]
    token = mint_wopi_token(file_id, user_id="u1", user_name="Mike")
    auth_client.post(f"/wopi/files/{file_id}/contents", params={"access_token": token}, content=b"v2 text")
    version_id = auth_client.get(f"/api/files/{file_id}/versions").json()["versions"][0]["id"]

    restored = auth_client.post(f"/api/files/{file_id}/versions/{version_id}/restore")
    assert restored.status_code == 200
    assert restored.json()["restored_version"] == 1

    download = auth_client.get(f"/api/files/{file_id}/download")
    assert download.content == b"v1 text"

    # Restoring kept the pre-restore state ("v2 text") as a new version too.
    versions_after = auth_client.get(f"/api/files/{file_id}/versions").json()["versions"]
    assert len(versions_after) == 2
