"""Track low ChatGPT/OpenAI (and Grok) credit / quota warnings for IT alerts.

OpenAI does not expose remaining prepaid balance on normal project keys. We therefore:
1. Record billing/quota errors returned by the chat APIs, and
2. Optionally compare month-to-date spend (Admin API) against OPENAI_MONTHLY_BUDGET_USD.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import Settings, get_settings

logger = logging.getLogger(__name__)

_CREDIT_ERROR_CODES = {
    "insufficient_quota",
    "credit_balance_exhausted",
    "billing_not_active",
    "billing_hard_limit_reached",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
}

# In-process last alerts (survives within a running worker; good enough for Railway).
_last_alerts: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def note_provider_error(provider: str, *, status_code: int, payload: Any = None, message: str = "") -> None:
    """Remember a billing/quota failure so IT Masters see an in-app alert."""
    code = ""
    detail = (message or "").strip()
    if isinstance(payload, dict):
        err = payload.get("error") if isinstance(payload.get("error"), dict) else payload
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("type") or "").strip()
            detail = str(err.get("message") or detail or "").strip()
    lowered = f"{code} {detail}".lower()
    is_credit = (
        code in _CREDIT_ERROR_CODES
        or "insufficient_quota" in lowered
        or "credit" in lowered
        or "billing" in lowered
        or "spend limit" in lowered
        or status_code in {402}
    )
    if not is_credit and status_code != 429:
        return
    if status_code == 429 and not is_credit:
        # Plain rate limits are not credit alerts - but still log them so a
        # provider whose 429 body doesn't match any known credit/quota
        # wording isn't dropped completely silently.
        logger.debug("Dropped 429 from %s as a plain rate limit (code=%s): %s", provider, code, detail)
        return

    key = "gpt" if provider in {"gpt", "openai", "azure"} else provider
    _last_alerts[key] = {
        "provider": key,
        "level": "critical",
        "code": code or f"http_{status_code}",
        "message": detail or f"{provider} API returned HTTP {status_code}",
        "updated_at": _now_iso(),
        "source": "api_error",
    }
    logger.warning("Recorded AI credit alert provider=%s code=%s", key, code or status_code)


def clear_provider_alert(provider: str) -> None:
    key = "gpt" if provider in {"gpt", "openai", "azure"} else provider
    _last_alerts.pop(key, None)


def _month_start_unix() -> int:
    now = datetime.now(timezone.utc)
    start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    return int(start.timestamp())


def _openai_month_spend_usd(settings: Settings) -> float | None:
    admin_key = (settings.openai_admin_api_key or "").strip()
    if not admin_key:
        return None
    try:
        with httpx.Client(timeout=15.0) as client:
            response = client.get(
                "https://api.openai.com/v1/organization/costs",
                params={"start_time": _month_start_unix(), "bucket_width": "1d", "limit": 31},
                headers={"Authorization": f"Bearer {admin_key}"},
            )
            if response.status_code >= 400:
                logger.warning("OpenAI costs API failed: HTTP %s", response.status_code)
                return None
            payload = response.json()
        total = 0.0
        for bucket in payload.get("data") or []:
            for row in bucket.get("results") or []:
                amount = row.get("amount") or {}
                try:
                    total += float(amount.get("value") or 0)
                except (TypeError, ValueError):
                    continue
        return total
    except Exception:  # noqa: BLE001
        logger.exception("OpenAI month spend lookup failed")
        return None


def get_ai_credit_alerts(settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    alerts: list[dict[str, Any]] = []

    # Proactive ChatGPT budget watch (Admin API key + monthly budget required).
    budget = float(settings.openai_monthly_budget_usd or 0)
    threshold = float(settings.openai_credit_alert_threshold or 0.8)
    if budget > 0 and (settings.openai_admin_api_key or "").strip():
        spend = _openai_month_spend_usd(settings)
        if spend is not None:
            ratio = spend / budget if budget else 0.0
            if ratio >= threshold:
                alerts.append(
                    {
                        "provider": "gpt",
                        "level": "critical" if ratio >= 1.0 else "warning",
                        "code": "budget_threshold",
                        "message": (
                            f"ChatGPT/OpenAI Monatskosten liegen bei ca. ${spend:.2f} "
                            f"von ${budget:.2f} Budget ({ratio:.0%})."
                        ),
                        "spend_usd": round(spend, 2),
                        "budget_usd": budget,
                        "updated_at": _now_iso(),
                        "source": "budget",
                    }
                )
            else:
                # Healthy spend can clear a previous budget alert, but keep API-error alerts.
                existing = _last_alerts.get("gpt")
                if existing and existing.get("source") == "budget":
                    clear_provider_alert("gpt")

    for alert in _last_alerts.values():
        # Prefer budget alert over stale duplicate for same provider.
        if any(item.get("provider") == alert.get("provider") and item.get("source") == "budget" for item in alerts):
            continue
        # Drop very old API-error alerts (>7 days) so a one-off failure doesn't linger forever.
        try:
            updated = datetime.fromisoformat(str(alert.get("updated_at", "")).replace("Z", "+00:00"))
            age = time.time() - updated.timestamp()
            if age > 7 * 24 * 3600:
                continue
        except Exception:  # noqa: BLE001
            pass
        alerts.append(alert)

    return alerts
