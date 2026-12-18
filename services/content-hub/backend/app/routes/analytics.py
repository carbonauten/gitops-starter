from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from ..analytics_service import build_analytics_overview
from ..config import get_settings
from ..database import get_db
from ..dependencies import get_current_user
from ..shop_bot_protection import client_ip, enforce_rate_limit
from ..website_analytics_service import (
    allowed_origins,
    build_website_overview,
    is_bot,
    parse_payload,
    record_page_view,
)

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/overview")
def analytics_overview(
    days: int = Query(default=90, ge=7, le=365),
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
) -> dict:
    return {"overview": build_analytics_overview(db, days=days)}


@router.get("/website")
def website_overview(
    days: int = Query(default=30, ge=7, le=365),
    db: Session = Depends(get_db),
    _user: dict = Depends(get_current_user),
) -> dict:
    return {"website": build_website_overview(db, days=days)}


@router.post("/pageview", status_code=204)
async def website_pageview(request: Request, db: Session = Depends(get_db)) -> Response:
    """Public, unauthenticated, cookie-less page-view beacon for the marketing website.

    The browser sends a ``text/plain`` JSON body with ``mode: "no-cors"`` so no CORS
    preflight is needed. Always answers 204 (even for ignored hits) so the endpoint
    reveals nothing; only requests whose Origin is allow-listed are recorded.
    """
    settings = get_settings()
    origin = (request.headers.get("origin") or "").rstrip("/").lower()
    if origin not in allowed_origins(settings):
        return Response(status_code=204)
    enforce_rate_limit(request, bucket="website-pageview", limit=120, window_seconds=60)

    user_agent = request.headers.get("user-agent", "")
    if is_bot(user_agent):
        return Response(status_code=204)
    body = await request.body()
    if len(body) > 2048:
        return Response(status_code=204)
    fields = parse_payload(body)
    if fields is None:
        return Response(status_code=204)

    record_page_view(
        db,
        settings,
        site=urlparse(origin).hostname or origin,
        fields=fields,
        ip=client_ip(request),
        user_agent=user_agent,
    )
    return Response(status_code=204)
