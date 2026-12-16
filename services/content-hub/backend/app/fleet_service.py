"""Read-only integration with Fleet (fleetdm.com), the open-source MDM
already deployed on Railway at https://devices.elphen.ag (see the Fleet MDM
initiative Phases 1-2: Fleet itself, Apple MDM + Android Enterprise setup).
This module only lists/reads hosts from Fleet's REST API (core/free edition,
no license needed) for the "Geräteverwaltung" admin page - see
routes/fleet_devices.py. No write/remote-action endpoints (lock/wipe/reboot)
are implemented here by design; this phase is read-only.

Field names below are verified against Fleet's own REST API reference
(docs/API/rest-api.md in github.com/fleetdm/fleet, "List hosts" and "Get
host" sections, fetched 2026-12-16), not guessed. Notable shape notes:
  - `hostname` is the host's FQDN (e.g. "annas-macbook-pro.local");
    `display_name` is the human-friendly name (e.g. "Anna's MacBook Pro") -
    prefer `display_name`, falling back to `hostname` when empty.
  - `end_users` (IdP-linked end user info, used here as "owner") is NOT
    included in "List hosts" unless the `populate_end_users=true` query
    param is passed; it IS included by default in "Get host".
  - `issues.failing_policies_count` and `mdm.enrollment_status` are nested
    objects, not top-level fields.
  - `mdm` may be entirely absent for hosts with no MDM enrollment info
    (e.g. some Linux hosts), so it's always read defensively.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import get_settings

logger = logging.getLogger(__name__)

# Fleet's `platform` field uses osquery-style identifiers - map to the
# human-readable labels shown in the Fleet UI itself.
_PLATFORM_LABELS: dict[str, str] = {
    "darwin": "macOS",
    "windows": "Windows",
    "linux": "Linux",
    "ubuntu": "Linux",
    "rhel": "Linux",
    "ios": "iOS",
    "ipados": "iPadOS",
    "android": "Android",
    "chrome": "ChromeOS",
}

# Fleet paginates "List hosts"; this company's fleet is small enough that a
# single large page covers every managed device without implementing paging.
_LIST_PER_PAGE = 500


class FleetConfigError(Exception):
    """Raised when FLEET_API_URL or FLEET_API_TOKEN is unset/empty."""


class FleetApiError(Exception):
    """Raised when Fleet is unreachable, rejects the request, or returns an
    unexpected payload. Carries the original status code when available so
    the route layer can decide how to present it (e.g. passing through a 404
    for a device that no longer exists in Fleet)."""

    def __init__(self, message: str, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)


def _require_config() -> tuple[str, str]:
    settings = get_settings()
    api_url = settings.fleet_api_url.strip()
    api_token = settings.fleet_api_token.strip()
    if not api_url or not api_token:
        raise FleetConfigError("fleet_not_configured")
    return api_url.rstrip("/"), api_token


def _client(api_url: str, api_token: str) -> httpx.Client:
    return httpx.Client(
        base_url=api_url,
        headers={"Authorization": f"Bearer {api_token}", "Accept": "application/json"},
        timeout=15.0,
    )


def _platform_label(platform: str) -> str:
    return _PLATFORM_LABELS.get((platform or "").lower(), platform or "Unknown")


def _owner_name(host: dict[str, Any]) -> str | None:
    """Best-effort "assigned user" from Fleet's IdP-linked end user info.
    Only present when the caller requested it (list) or always (get host)."""
    end_users = host.get("end_users") or []
    if not end_users or not isinstance(end_users, list):
        return None
    first = end_users[0] or {}
    if not isinstance(first, dict):
        return None
    return first.get("idp_full_name") or first.get("idp_username") or None


def _map_host(host: dict[str, Any], *, detail: bool = False) -> dict[str, Any]:
    issues = host.get("issues") or {}
    mdm = host.get("mdm") or {}
    platform = host.get("platform") or ""

    mapped: dict[str, Any] = {
        "id": host.get("id"),
        "name": host.get("display_name") or host.get("hostname") or "",
        "hostname": host.get("hostname") or "",
        "owner": _owner_name(host),
        "platform": platform,
        "platform_label": _platform_label(platform),
        "os_name": host.get("os_name") or "",
        "os_version": host.get("os_version") or "",
        "status": host.get("status") or "unknown",
        "enrollment_status": mdm.get("enrollment_status") or "Off",
        "seen_time": host.get("seen_time"),
        "last_restarted_at": host.get("last_restarted_at"),
        "failing_policies_count": int(issues.get("failing_policies_count") or 0),
    }

    if detail:
        mapped["hardware_serial"] = host.get("hardware_serial") or ""
        mapped["hardware_model"] = host.get("hardware_model") or ""
        mapped["hardware_vendor"] = host.get("hardware_vendor") or ""
        mapped["uuid"] = host.get("uuid") or ""
        mapped["last_enrolled_at"] = host.get("last_enrolled_at")

    return mapped


def _raise_for_response(response: httpx.Response, *, context: str) -> None:
    if response.status_code == 200:
        return
    logger.warning("Fleet API %s failed: %s %s", context, response.status_code, response.text[:500])
    if response.status_code in (401, 403):
        raise FleetApiError("fleet_auth_failed", status_code=response.status_code)
    if response.status_code == 404:
        raise FleetApiError("fleet_device_not_found", status_code=404)
    raise FleetApiError("fleet_api_error", status_code=response.status_code)


def list_devices() -> list[dict[str, Any]]:
    """GET /api/v1/fleet/hosts - returns a slim DTO per device. Passes
    `populate_end_users=true` so each host's IdP-linked "owner" is included
    (Fleet omits it from the list endpoint otherwise - see module docstring).
    """
    api_url, api_token = _require_config()

    try:
        with _client(api_url, api_token) as client:
            response = client.get(
                "/api/v1/fleet/hosts",
                params={"per_page": _LIST_PER_PAGE, "populate_end_users": "true"},
            )
    except httpx.HTTPError as exc:
        logger.warning("Fleet API list hosts request failed: %s", exc)
        raise FleetApiError("fleet_unreachable") from exc

    _raise_for_response(response, context="list hosts")

    try:
        payload = response.json()
    except ValueError as exc:
        raise FleetApiError("fleet_api_error") from exc

    hosts = payload.get("hosts") if isinstance(payload, dict) else None
    if not isinstance(hosts, list):
        return []
    return [_map_host(host) for host in hosts if isinstance(host, dict)]


def get_device(host_id: int) -> dict[str, Any]:
    """GET /api/v1/fleet/hosts/{id} - returns a slim DTO plus detail-only
    fields (serial number, hardware model) for a single device."""
    api_url, api_token = _require_config()

    try:
        with _client(api_url, api_token) as client:
            response = client.get(f"/api/v1/fleet/hosts/{host_id}")
    except httpx.HTTPError as exc:
        logger.warning("Fleet API get host request failed: %s", exc)
        raise FleetApiError("fleet_unreachable") from exc

    _raise_for_response(response, context="get host")

    try:
        payload = response.json()
    except ValueError as exc:
        raise FleetApiError("fleet_api_error") from exc

    host = payload.get("host") if isinstance(payload, dict) else None
    if not isinstance(host, dict):
        raise FleetApiError("fleet_api_error")
    return _map_host(host, detail=True)
