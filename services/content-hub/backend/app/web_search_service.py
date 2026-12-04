"""Lightweight public-web retrieval for Ask elphen when platform sources are empty.

Uses DuckDuckGo HTML (same parser as reputation crawler) so GPT/Grok/Codex-style
models can answer general questions with fresh snippets — without requiring a
special search-only OpenAI/xAI SKU. Provider-native search is attempted first in
ai_service.generate_web_answer when available.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote_plus

import httpx

from .reputation_crawler import parse_duckduckgo_html, parse_news_rss

logger = logging.getLogger(__name__)

_DDG_URL = "https://html.duckduckgo.com/html/?q={query}"
_NEWS_URL = "https://news.google.com/rss/search?q={query}&hl=de&gl=DE&ceid=DE:de"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; elphen-ask/1.0; +https://app.carbonauten.com) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}


def search_public_web(query: str, *, limit: int = 6) -> list[dict[str, str]]:
    """Return [{title, url, snippet}] from the public web."""
    cleaned = (query or "").strip()
    if len(cleaned) < 2:
        return []

    results: list[dict[str, str]] = []
    seen: set[str] = set()

    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers=_HEADERS) as client:
            ddg = client.get(_DDG_URL.format(query=quote_plus(cleaned)))
            if ddg.status_code < 400:
                for item in parse_duckduckgo_html(ddg.text):
                    url = (item.get("url") or "").strip()
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    results.append(
                        {
                            "title": item.get("title") or url,
                            "url": url,
                            "snippet": item.get("snippet") or "",
                        }
                    )
                    if len(results) >= limit:
                        return results

            news = client.get(_NEWS_URL.format(query=quote_plus(cleaned)))
            if news.status_code < 400:
                for item in parse_news_rss(news.text, limit=limit):
                    url = (item.get("url") or "").strip()
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    results.append(
                        {
                            "title": item.get("title") or url,
                            "url": url,
                            "snippet": item.get("snippet") or item.get("description") or "",
                        }
                    )
                    if len(results) >= limit:
                        break
    except Exception:  # noqa: BLE001
        logger.exception("Public web search failed for query=%r", cleaned[:120])

    return results[:limit]


def format_web_context(hits: list[dict[str, str]]) -> str:
    blocks: list[str] = []
    for index, hit in enumerate(hits, start=1):
        blocks.append(
            f"[{index}] title={hit.get('title') or '-'}\n"
            f"url={hit.get('url') or '-'}\n"
            f"snippet={hit.get('snippet') or '-'}"
        )
    return "\n\n".join(blocks)


def web_hits_as_dicts(hits: list[dict[str, str]]) -> list[dict[str, Any]]:
    return [
        {
            "title": hit.get("title") or "",
            "url": hit.get("url") or "",
            "snippet": hit.get("snippet") or "",
        }
        for hit in hits
        if hit.get("url")
    ]
