from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import require_device_manager
from ..fleet_service import FleetApiError, FleetConfigError, get_device, list_devices

router = APIRouter(prefix="/api/fleet-devices", tags=["fleet-devices"])


@router.get("")
def get_fleet_devices(_user: dict = Depends(require_device_manager)) -> dict:
    try:
        devices = list_devices()
    except FleetConfigError as exc:
        raise HTTPException(status_code=503, detail="fleet_not_configured") from exc
    except FleetApiError as exc:
        raise HTTPException(status_code=502, detail="fleet_api_error") from exc
    return {"devices": devices}


@router.get("/{device_id}")
def get_fleet_device(device_id: int, _user: dict = Depends(require_device_manager)) -> dict:
    try:
        device = get_device(device_id)
    except FleetConfigError as exc:
        raise HTTPException(status_code=503, detail="fleet_not_configured") from exc
    except FleetApiError as exc:
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail="not_found") from exc
        raise HTTPException(status_code=502, detail="fleet_api_error") from exc
    return {"device": device}
