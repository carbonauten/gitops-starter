import zipfile
from io import BytesIO


def test_libreoffice_info_lists_desktop_downloads(auth_client):
    response = auth_client.get("/api/libreoffice")
    assert response.status_code == 200
    payload = response.json()
    assert "online_editing_available" in payload
    assert payload["download_version"]
    assert len(payload["downloads"]) >= 4
    assert any(item["id"] == "windows-x64" for item in payload["downloads"])
    assert any(item["kind"] == "portal" for item in payload["downloads"])
    assert {app["id"] for app in payload["apps"]} == {"writer", "calc", "impress"}


def test_build_blank_odf_is_valid_zip():
    from app.libreoffice_service import build_blank_odf

    for kind in ("writer", "calc", "impress"):
        data, ext, mime = build_blank_odf(kind, title="Test")
        assert data[:2] == b"PK"
        assert ext.startswith(".")
        assert "opendocument" in mime
        with zipfile.ZipFile(BytesIO(data)) as zf:
            names = zf.namelist()
            assert names[0] == "mimetype"
            assert "content.xml" in names
            assert "META-INF/manifest.xml" in names
            assert zf.read("mimetype").decode() == mime


def test_create_libreoffice_writer_document(auth_client):
    response = auth_client.post(
        "/api/libreoffice/documents",
        json={"kind": "writer", "title": "Test Writer", "open_editor": False},
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["file"]["original_name"].endswith(".odt")
    assert payload["file"]["id"]
    assert payload["session"] is None

    listed = auth_client.get("/api/files", params={"source": "platform"})
    assert listed.status_code == 200
    names = [item["original_name"] for item in listed.json().get("files", [])]
    assert any(name.endswith(".odt") for name in names)


def test_health_exposes_libreoffice_flags(auth_client):
    response = auth_client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert "collabora_configured" in payload
    assert "libreoffice_online_available" in payload
    assert "libreoffice_download_version" in payload
