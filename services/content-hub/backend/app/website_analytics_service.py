"""Cookie-less, privacy-friendly page-view collection for public websites."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import Settings
from .database import WebsitePageView

_BOT_RE = re.compile(r"bot|crawl|spider|slurp|headless|preview|monitor|curl|python-requests", re.I)
_LANG_RE = re.compile(r"^[a-z]{2}(?:[-_][A-Za-z]{2,4})?$")
_SKIP_PATH_PREFIXES = ("/wp-admin", "/wp-login", "/wp-json")


def allowed_origins(settings: Settings) -> set[str]:
    return {o.strip().rstrip("/").lower() for o in settings.website_analytics_origins.split(",") if o.strip()}


def is_bot(user_agent: str) -> bool:
    return not user_agent or bool(_BOT_RE.search(user_agent))


def visitor_hash(settings: Settings, ip: str, user_agent: str, today: date | None = None) -> str:
    """Daily-rotating hash: unique per day, not linkable across days."""
    day = (today or datetime.now(timezone.utc).date()).isoformat()
    raw = f"{settings.session_secret}|{day}|{ip}|{user_agent}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def parse_payload(body: bytes) -> dict[str, str] | None:
    """Parse the beacon body (sent as text/plain JSON); returns cleaned fields or None."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None

    path = str(data.get("path") or "/").split("?", 1)[0].split("#", 1)[0][:500]
    if not path.startswith("/") or path.startswith(_SKIP_PATH_PREFIXES):
        return None

    lang = str(data.get("lang") or "")[:10]
    lang = lang.split("-", 1)[0].split("_", 1)[0].lower() if _LANG_RE.match(lang) else ""

    referrer_host = ""
    referrer = str(data.get("referrer") or "")[:500]
    if referrer:
        referrer_host = (urlparse(referrer).hostname or "")[:200].lower().removeprefix("www.")
    return {"path": path, "lang": lang, "referrer_host": referrer_host}


def record_page_view(
    db: Session,
    settings: Settings,
    *,
    site: str,
    fields: dict[str, str],
    ip: str,
    user_agent: str,
) -> None:
    # Own-site referrers are internal navigation, not a traffic source.
    referrer_host = fields["referrer_host"]
    if referrer_host and referrer_host == site.removeprefix("www."):
        referrer_host = ""
    db.add(
        WebsitePageView(
            site=site[:100],
            path=fields["path"],
            lang=fields["lang"],
            referrer_host=referrer_host,
            visitor_hash=visitor_hash(settings, ip, user_agent),
        )
    )
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(30, settings.website_analytics_retention_days))
    # Cheap opportunistic retention sweep (indexed on created_at).
    if int(datetime.now(timezone.utc).timestamp()) % 50 == 0:
        db.execute(delete(WebsitePageView).where(WebsitePageView.created_at < cutoff))
    db.commit()


def build_website_overview(db: Session, *, days: int = 30, site: str | None = None) -> dict[str, Any]:
    days = max(7, min(days, 365))
    today = datetime.now(timezone.utc).date()
    since = datetime.now(timezone.utc) - timedelta(days=days)

    query = select(WebsitePageView).where(WebsitePageView.created_at >= since)
    if site:
        query = query.where(WebsitePageView.site == site)
    rows = list(db.scalars(query).all())

    views_by_day: dict[str, int] = defaultdict(int)
    visitors_by_day: dict[str, set[str]] = defaultdict(set)
    pages: Counter[str] = Counter()
    langs: Counter[str] = Counter()
    referrers: Counter[str] = Counter()
    sites: set[str] = set()
    for row in rows:
        created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
        key = created.astimezone(timezone.utc).date().isoformat()
        views_by_day[key] += 1
        visitors_by_day[key].add(row.visitor_hash)
        pages[row.path] += 1
        langs[row.lang or "unknown"] += 1
        referrers[row.referrer_host or "direct"] += 1
        sites.add(row.site)

    by_day = []
    cursor = today - timedelta(days=days - 1)
    while cursor <= today:
        key = cursor.isoformat()
        by_day.append({"date": key, "views": views_by_day.get(key, 0), "visitors": len(visitors_by_day.get(key, ()))})
        cursor += timedelta(days=1)

    def top(counter: Counter[str], n: int = 10) -> list[dict[str, Any]]:
        return [{"key": k, "count": c} for k, c in counter.most_common(n)]

    return {
        "range_days": days,
        "sites": sorted(sites),
        "views": len(rows),
        # Sum of per-day uniques: the same person on two days counts twice (no cross-day tracking).
        "visitors": sum(len(v) for v in visitors_by_day.values()),
        "by_day": by_day,
        "top_pages": top(pages),
        "by_lang": top(langs),
        "top_referrers": top(referrers),
    }
