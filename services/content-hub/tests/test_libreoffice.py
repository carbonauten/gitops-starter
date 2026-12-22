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
    assert payload["templates"].keys() == {"writer", "calc", "impress"}
    assert "blank" in payload["templates"]["writer"]
    assert "letter" in payload["templates"]["writer"]


def test_build_blank_odf_is_valid_zip():
    from app.libreoffice_service import TEMPLATES, build_blank_odf

    for kind, templates in TEMPLATES.items():
        for template in templates:
            data, ext, mime = build_blank_odf(kind, title="Test", template=template)
            assert data[:2] == b"PK"
            assert ext.startswith(".")
            assert "opendocument" in mime
            with zipfile.ZipFile(BytesIO(data)) as zf:
                names = zf.namelist()
                assert names[0] == "mimetype"
                assert "content.xml" in names
                assert "styles.xml" in names
                assert "META-INF/manifest.xml" in names
                assert zf.read("mimetype").decode() == mime
                # Non-blank templates must actually seed distinct content, not
                # just succeed structurally.
                content = zf.read("content.xml").decode()
                if template != "blank":
                    assert "Test" in content or len(content) > 300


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


def test_create_libreoffice_document_from_template(auth_client):
    response = auth_client.post(
        "/api/libreoffice/documents",
        json={"kind": "writer", "template": "letter", "title": "Test Letter", "open_editor": False},
    )
    assert response.status_code == 201
    assert response.json()["file"]["original_name"].endswith(".odt")


def test_create_libreoffice_document_rejects_unknown_template(auth_client):
    response = auth_client.post(
        "/api/libreoffice/documents",
        json={"kind": "writer", "template": "does-not-exist", "title": "Test", "open_editor": False},
    )
    assert response.status_code == 422


def test_create_libreoffice_document_rejects_template_from_wrong_kind(auth_client):
    response = auth_client.post(
        "/api/libreoffice/documents",
        json={"kind": "calc", "template": "letter", "title": "Test", "open_editor": False},
    )
    assert response.status_code == 422


def test_health_exposes_libreoffice_flags(auth_client):
    response = auth_client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert "collabora_configured" in payload
    assert "libreoffice_online_available" in payload
    assert "libreoffice_download_version" in payload
