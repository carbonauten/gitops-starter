from unittest.mock import patch

import httpx


class FakeResponse:
    """Standalone fake, not a real httpx.Response - patching httpx.Client
    directly would also hijack the TestClient's own httpx-based transport
    (see test_mail_server.py for the same pattern used against Mailcow)."""

    def __init__(self, status_code: int, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or (str(payload) if payload is not None else "")

    def json(self):
        return self._payload


class FakeFleetClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.requests: list[tuple[str, dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def get(self, path, params=None):
        self.requests.append((path, params or {}))
        return self._responses.pop(0)


_LIST_HOST = {
    "id": 1,
    "hostname": "annas-macbook-pro.local",
    "display_name": "Anna's MacBook Pro",
    "platform": "darwin",
    "os_name": "macOS",
    "os_version": "15.2",
    "status": "online",
    "seen_time": "2026-12-10T06:03:39Z",
    "last_restarted_at": "2026-12-01T03:01:45Z",
    "issues": {"failing_policies_count": 1},
    "mdm": {"enrollment_status": "On (automatic)"},
    "end_users": [{"idp_full_name": "Anna Chao", "idp_username": "anna@acme.com"}],
}

_GET_HOST = {
    **_LIST_HOST,
    "hardware_serial": "C0124FXASD6G",
    "hardware_model": "MacBookPro17,1",
    "hardware_vendor": "Apple Inc.",
    "uuid": "392547dc-0000-0000-a87a-d701ff75bc65",
    "last_enrolled_at": "2026-11-01T02:02:22Z",
}


def _configure_fleet(monkeypatch):
    monkeypatch.setenv("FLEET_API_URL", "https://devices.elphen.ag")
    monkeypatch.setenv("FLEET_API_TOKEN", "test-fleet-token")
    from app.config import get_settings

    get_settings.cache_clear()


def test_editor_cannot_access_fleet_devices(auth_client):
    response = auth_client.get("/api/fleet-devices")
    assert response.status_code == 403


def test_editor_cannot_access_fleet_device_detail(auth_client):
    response = auth_client.get("/api/fleet-devices/1")
    assert response.status_code == 403


def test_it_master_gets_not_configured_when_unset(it_auth_client):
    response = it_auth_client.get("/api/fleet-devices")
    assert response.status_code == 503
    assert response.json()["code"] == "fleet_not_configured"


def test_it_master_lists_devices_when_configured(it_auth_client, monkeypatch):
    _configure_fleet(monkeypatch)
    fake_client = FakeFleetClient([FakeResponse(200, {"hosts": [_LIST_HOST]})])

    with patch("app.fleet_service._client", return_value=fake_client):
        response = it_auth_client.get("/api/fleet-devices")

    assert response.status_code == 200
    devices = response.json()["devices"]
    assert len(devices) == 1
    device = devices[0]
    assert device["id"] == 1
    assert device["name"] == "Anna's MacBook Pro"
    assert device["hostname"] == "annas-macbook-pro.local"
    assert device["platform"] == "darwin"
    assert device["platform_label"] == "macOS"
    assert device["os_version"] == "15.2"
    assert device["status"] == "online"
    assert device["enrollment_status"] == "On (automatic)"
    assert device["failing_policies_count"] == 1
    assert device["owner"] == "Anna Chao"

    path, params = fake_client.requests[0]
    assert path == "/api/v1/fleet/hosts"
    assert params["populate_end_users"] == "true"


def test_it_master_gets_device_detail_when_configured(it_auth_client, monkeypatch):
    _configure_fleet(monkeypatch)
    fake_client = FakeFleetClient([FakeResponse(200, {"host": _GET_HOST})])

    with patch("app.fleet_service._client", return_value=fake_client):
        response = it_auth_client.get("/api/fleet-devices/1")

    assert response.status_code == 200
    device = response.json()["device"]
    assert device["id"] == 1
    assert device["hardware_serial"] == "C0124FXASD6G"
    assert device["hardware_model"] == "MacBookPro17,1"

    path, _params = fake_client.requests[0]
    assert path == "/api/v1/fleet/hosts/1"


def test_device_detail_not_found_passes_through_404(it_auth_client, monkeypatch):
    _configure_fleet(monkeypatch)
    fake_client = FakeFleetClient([FakeResponse(404, {"message": "not found"})])

    with patch("app.fleet_service._client", return_value=fake_client):
        response = it_auth_client.get("/api/fleet-devices/999")

    assert response.status_code == 404


def test_fleet_auth_failure_returns_502(it_auth_client, monkeypatch):
    _configure_fleet(monkeypatch)
    fake_client = FakeFleetClient([FakeResponse(401, {"message": "unauthorized"})])

    with patch("app.fleet_service._client", return_value=fake_client):
        response = it_auth_client.get("/api/fleet-devices")

    assert response.status_code == 502
    assert response.json()["code"] == "fleet_api_error"


def test_fleet_network_error_returns_502(it_auth_client, monkeypatch):
    _configure_fleet(monkeypatch)

    class RaisingClient:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def get(self, path, params=None):
            raise httpx.ConnectError("connection failed")

    with patch("app.fleet_service._client", return_value=RaisingClient()):
        response = it_auth_client.get("/api/fleet-devices")

    assert response.status_code == 502
    assert response.json()["code"] == "fleet_api_error"
