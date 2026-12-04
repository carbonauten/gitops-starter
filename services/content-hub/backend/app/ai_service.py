from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from .config import Settings, get_settings
from .schemas import SearchResult

logger = logging.getLogger(__name__)


def extract_json_object(raw: str) -> dict[str, Any] | None:
    """Parse a JSON object from model output without greedy brace matching."""
    text = (raw or "").strip()
    if not text:
        return None

    candidates: list[str] = []
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        candidates.append(fence.group(1).strip())
    candidates.append(text)

    decoder = json.JSONDecoder()
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        start = candidate.find("{")
        if start < 0:
            continue
        try:
            parsed, _end = decoder.raw_decode(candidate[start:])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def extract_json_array(raw: str) -> list[Any] | None:
    text = (raw or "").strip()
    if not text:
        return None

    candidates: list[str] = []
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        candidates.append(fence.group(1).strip())
    candidates.append(text)

    decoder = json.JSONDecoder()
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass
        start = candidate.find("[")
        if start < 0:
            continue
        try:
            parsed, _end = decoder.raw_decode(candidate[start:])
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


AskModel = str  # "gpt" | "grok"


def gpt_configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.gpt_configured)


def grok_configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.grok_configured)


def ai_configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return gpt_configured(settings) or grok_configured(settings)


def available_ask_models(settings: Settings | None = None) -> list[str]:
    settings = settings or get_settings()
    models: list[str] = []
    if gpt_configured(settings):
        models.append("gpt")
    if grok_configured(settings):
        models.append("grok")
    return models


def resolve_ask_model(requested: str | None = None, settings: Settings | None = None) -> str | None:
    """Pick a usable Ask model: requested if available, else configured default, else first available."""
    settings = settings or get_settings()
    available = available_ask_models(settings)
    if not available:
        return None
    choice = (requested or "").strip().lower()
    if choice in available:
        return choice
    default = (settings.ask_default_model or "gpt").strip().lower()
    if default in available:
        return default
    return available[0]


def _chat_completion(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 700,
    model: str | None = None,
    timeout: float = 45.0,
) -> str | None:
    result = chat_completion_raw(messages, max_tokens=max_tokens, model=model, timeout=timeout)
    if not result:
        return None
    content = result.get("content")
    return str(content).strip() if content else None


def chat_completion_raw(
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 700,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    temperature: float = 0.2,
    model: str | None = None,
    timeout: float = 45.0,
) -> dict[str, Any] | None:
    """Call chat completions; optionally with tools. Returns assistant message fields."""
    settings = get_settings()
    provider = resolve_ask_model(model, settings)
    if not provider:
        return None

    try:
        if provider == "grok":
            url = "https://api.x.ai/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {settings.xai_api_key.strip()}",
                "Content-Type": "application/json",
            }
            body: dict[str, Any] = {
                "model": settings.xai_model.strip() or "grok-3-mini",
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        elif settings.azure_openai_endpoint.strip() and settings.azure_openai_api_key.strip():
            url = (
                f"{settings.azure_openai_endpoint.rstrip('/')}"
                f"/openai/deployments/{settings.azure_openai_deployment}"
                f"/chat/completions?api-version=2024-06-01"
            )
            headers = {"api-key": settings.azure_openai_api_key.strip(), "Content-Type": "application/json"}
            body = {
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        else:
            url = "https://api.openai.com/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {settings.openai_api_key.strip()}",
                "Content-Type": "application/json",
            }
            body = {
                "model": settings.openai_model.strip() or "gpt-4o-mini",
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }

        if tools:
            body["tools"] = tools
            if tool_choice is not None:
                body["tool_choice"] = tool_choice
            else:
                body["tool_choice"] = "auto"

        with httpx.Client(timeout=timeout) as client:
            response = client.post(url, headers=headers, json=body)
            if response.status_code >= 400:
                try:
                    err_payload = response.json()
                except Exception:  # noqa: BLE001
                    err_payload = {"error": {"message": response.text[:300]}}
                from .ai_credit_service import note_provider_error

                note_provider_error(provider, status_code=response.status_code, payload=err_payload)
                response.raise_for_status()
            payload = response.json()
        from .ai_credit_service import clear_provider_alert

        clear_provider_alert(provider)
        choices = payload.get("choices") or []
        if not choices:
            return None
        message = choices[0].get("message") or {}
        tool_calls = message.get("tool_calls") or []
        normalized_calls: list[dict[str, Any]] = []
        for call in tool_calls:
            function = call.get("function") or {}
            normalized_calls.append(
                {
                    "id": call.get("id") or "",
                    "name": function.get("name") or "",
                    "arguments": function.get("arguments") or "{}",
                }
            )
        return {
            "content": message.get("content"),
            "tool_calls": normalized_calls,
            "raw_message": message,
            "provider": provider,
            "citations": payload.get("citations") or [],
        }
    except Exception:  # noqa: BLE001
        logger.exception("AI chat completion failed (provider=%s)", provider)
        return None


def expand_search_query(question: str, language: str = "de", *, model: str | None = None) -> str:
    prompt = (
        "Extract the best short keyword search query (max 6 words) from the user question. "
        f"Reply with the query only, in language {language}.\n\n"
        f"Question: {question.strip()}"
    )
    # Keep this call short — Ask already has a keyword fallback, and a slow expand
    # alone can push the whole /ask request past the browser timeout.
    expanded = _chat_completion(
        [
            {"role": "system", "content": "You extract concise search keywords. Reply with plain text only."},
            {"role": "user", "content": prompt},
        ],
        max_tokens=40,
        model=model,
        timeout=12.0,
    )
    if not expanded:
        return question.strip()
    return expanded.strip().strip(chr(34)).strip(chr(39))


LANG_NAMES = {
    "de": "German",
    "en": "English",
    "zh-CN": "Simplified Chinese",
    "zh": "Simplified Chinese",
}


def generate_search_answer(
    question: str,
    results: list[SearchResult],
    *,
    language: str = "de",
    enriched_context: list[str] | None = None,
    model: str | None = None,
) -> str | None:
    if not results and not enriched_context:
        return None

    context_blocks = list(enriched_context or [])
    if not context_blocks:
        for index, item in enumerate(results[:8], start=1):
            context_blocks.append(
                f"[{index}] type={item.type} title={item.title}\n"
                f"status={item.status or '-'} snippet={item.snippet or '-'}"
            )
    context = "\n\n".join(context_blocks)
    lang_name = LANG_NAMES.get(language, language)
    system = (
        "You are Ask elphen, the internal knowledge assistant for elphen. "
        "Answer using ONLY the provided company sources (articles, files, certificates). "
        "Never invent facts outside the sources. If the answer is not in the sources, say so clearly. "
        f"Respond in {lang_name}. Be concise (max 6 sentences). "
        "Reference source numbers like [1] when relevant."
    )
    user = f"Question: {question.strip()}\n\nSources:\n{context}"
    return _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=500,
        model=model,
        timeout=25.0,
    )


def _try_provider_native_web_answer(
    question: str,
    *,
    language: str,
    model: str | None,
) -> dict[str, Any] | None:
    """Best-effort provider search (Grok live search / OpenAI search options)."""
    settings = get_settings()
    provider = resolve_ask_model(model, settings)
    if not provider:
        return None
    lang_name = LANG_NAMES.get(language, language)
    messages = [
        {
            "role": "system",
            "content": (
                "You are Ask elphen. Search the public web when needed and answer clearly. "
                f"Respond in {lang_name}. Be concise (max 8 sentences). Cite sources with URLs when possible."
            ),
        },
        {"role": "user", "content": question.strip()},
    ]

    try:
        if provider == "grok" and settings.xai_api_key.strip():
            url = "https://api.x.ai/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {settings.xai_api_key.strip()}",
                "Content-Type": "application/json",
            }
            body: dict[str, Any] = {
                "model": settings.xai_model.strip() or "grok-3-mini",
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": 700,
                "search_parameters": {
                    "mode": "on",
                    "return_citations": True,
                    "sources": [{"type": "web"}, {"type": "news"}],
                },
            }
            with httpx.Client(timeout=35.0) as client:
                response = client.post(url, headers=headers, json=body)
                if response.status_code >= 400:
                    from .ai_credit_service import note_provider_error

                    try:
                        err_payload = response.json()
                    except Exception:  # noqa: BLE001
                        err_payload = {"error": {"message": response.text[:300]}}
                    note_provider_error("grok", status_code=response.status_code, payload=err_payload)
                    return None
                payload = response.json()
            choice = (payload.get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content") or "").strip()
            if not content:
                return None
            citations = [
                {"title": "", "url": str(item), "snippet": ""}
                for item in (payload.get("citations") or [])
                if item
            ]
            return {"answer": content, "citations": citations, "provider": "grok"}

        if provider == "gpt" and settings.openai_api_key.strip() and not (
            settings.azure_openai_endpoint.strip() and settings.azure_openai_api_key.strip()
        ):
            # Responses API with hosted web_search tool (works with current OpenAI keys when enabled).
            url = "https://api.openai.com/v1/responses"
            headers = {
                "Authorization": f"Bearer {settings.openai_api_key.strip()}",
                "Content-Type": "application/json",
            }
            body = {
                "model": settings.openai_model.strip() or "gpt-4o-mini",
                "tools": [{"type": "web_search"}],
                "input": (
                    f"Answer in {lang_name}. Be concise (max 8 sentences) and cite sources.\n\n"
                    f"Question: {question.strip()}"
                ),
            }
            with httpx.Client(timeout=40.0) as client:
                response = client.post(url, headers=headers, json=body)
                if response.status_code >= 400:
                    from .ai_credit_service import note_provider_error

                    try:
                        err_payload = response.json()
                    except Exception:  # noqa: BLE001
                        err_payload = {"error": {"message": response.text[:300]}}
                    note_provider_error("gpt", status_code=response.status_code, payload=err_payload)
                    return None
                payload = response.json()
            text_parts: list[str] = []
            citations: list[dict[str, str]] = []
            for item in payload.get("output") or []:
                if item.get("type") == "message":
                    for part in item.get("content") or []:
                        if part.get("type") in {"output_text", "text"} and part.get("text"):
                            text_parts.append(str(part["text"]))
                        for annotation in part.get("annotations") or []:
                            if annotation.get("type") == "url_citation" and annotation.get("url"):
                                citations.append(
                                    {
                                        "title": str(annotation.get("title") or ""),
                                        "url": str(annotation.get("url")),
                                        "snippet": "",
                                    }
                                )
            content = "\n".join(text_parts).strip() or str(payload.get("output_text") or "").strip()
            if not content:
                return None
            from .ai_credit_service import clear_provider_alert

            clear_provider_alert("gpt")
            return {"answer": content, "citations": citations, "provider": "gpt"}
    except Exception:  # noqa: BLE001
        logger.exception("Provider-native web answer failed (model=%s)", model)
    return None


def generate_web_answer(
    question: str,
    *,
    language: str = "de",
    model: str | None = None,
) -> dict[str, Any] | None:
    """Answer from the public web via provider search and/or retrieved snippets + GPT/Grok."""
    settings = get_settings()
    if not settings.ask_web_search_enabled:
        return None
    if not ai_configured(settings):
        return None

    native = _try_provider_native_web_answer(question, language=language, model=model)
    if native and native.get("answer"):
        return native

    from .web_search_service import format_web_context, search_public_web, web_hits_as_dicts

    hits = search_public_web(question, limit=6)
    if not hits:
        return None

    lang_name = LANG_NAMES.get(language, language)
    context = format_web_context(hits)
    system = (
        "You are Ask elphen. The company knowledge base had no matching sources, "
        "so you answer using the provided public web search snippets. "
        "Do not invent URLs. If snippets are weak, say what is uncertain. "
        f"Respond in {lang_name}. Be concise (max 8 sentences). "
        "Reference snippet numbers like [1] when relevant."
    )
    content = _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Question: {question.strip()}\n\nWeb snippets:\n{context}"},
        ],
        max_tokens=650,
        model=model,
        timeout=30.0,
    )
    if not content:
        return None
    return {
        "answer": content,
        "citations": web_hits_as_dicts(hits),
        "provider": resolve_ask_model(model, settings),
    }


def translate_article(
    *,
    title: str,
    content: str,
    target_language: str,
    source_language: str | None = None,
) -> dict[str, str] | None:
    target = LANG_NAMES.get(target_language, target_language)
    source_hint = ""
    if source_language:
        source_hint = f" The source language is {LANG_NAMES.get(source_language, source_language)}."
    system = (
        "You translate internal company content for elphen. "
        "Preserve HTML structure and tags exactly. Translate visible text only. "
        "Return valid JSON with keys title and content only."
    )
    user = (
        f"Translate the following article into {target}.{source_hint}\n\n"
        f"TITLE:\n{title}\n\nCONTENT_HTML:\n{content}"
    )
    raw = _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=2500,
    )
    if not raw:
        return None
    parsed = extract_json_object(raw)
    if not parsed:
        return None
    translated_title = str(parsed.get("title", "")).strip()
    translated_content = str(parsed.get("content", "")).strip()
    if not translated_title and not translated_content:
        return None
    return {
        "title": translated_title or title,
        "content": translated_content or content,
        "target_language": target_language,
    }


def summarize_article(
    *,
    title: str,
    content: str,
    language: str = "de",
) -> str | None:
    lang_name = LANG_NAMES.get(language, language)
    plain = re.sub(r"<[^>]+>", " ", content or "")
    plain = " ".join(plain.split())
    system = (
        "You write short internal summaries for elphen employees. "
        f"Respond in {lang_name}. Use 3-5 bullet points. No preamble."
    )
    user = f"Title: {title}\n\nContent:\n{plain[:6000]}"
    return _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=400,
    )


def draft_email_reply(
    *,
    subject: str,
    body: str,
    sender_name: str = "",
    instructions: str = "",
    language: str = "de",
) -> str | None:
    """Plain-text reply draft to a mailbox message (Postfächer/IMAP and
    Outlook mail viewers both hand in plain text - HTML bodies are already
    tag-stripped by the caller)."""
    lang_name = LANG_NAMES.get(language, language)
    plain = re.sub(r"<[^>]+>", " ", body or "")
    plain = " ".join(plain.split())
    system = (
        "You draft professional email replies for an elphen employee. "
        f"Write in plain text (no HTML, no markdown), in {lang_name}. "
        "Be concise and polite. Do not invent facts, commitments, prices, dates, "
        "or promises that are not present in the original email or the instructions. "
        "No greeting placeholder guesswork beyond a generic opener - the employee will adjust names/signature."
    )
    sender_hint = f" from {sender_name}" if sender_name.strip() else ""
    instruction_hint = f"\n\nInstructions for the reply: {instructions.strip()}" if instructions.strip() else ""
    user = (
        f"Original email{sender_hint}.\nSubject: {subject}\n\n{plain[:6000]}"
        f"{instruction_hint}\n\nWrite a reply."
    )
    return _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=600,
    )


def translate_email_body(
    *,
    body: str,
    body_type: str,
    target_language: str,
) -> str | None:
    target = LANG_NAMES.get(target_language, target_language)
    if body_type == "html":
        system = (
            "You translate email content. Preserve HTML structure and tags exactly. "
            "Translate visible text only. Return only the translated HTML, no commentary."
        )
    else:
        system = (
            "You translate email content. Return only the translated plain text, no commentary."
        )
    user = f"Translate the following email body into {target}:\n\n{body[:8000]}"
    return _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=2000,
    )


REWRITE_TONES = {
    "professional": "clear, professional internal corporate tone",
    "concise": "shorter and more concise; cut fluff while keeping facts",
    "friendly": "friendly and approachable while remaining accurate",
    "formal": "formal and precise compliance-friendly tone",
}


def rewrite_article(
    *,
    title: str,
    content: str,
    tone: str = "professional",
    language: str | None = None,
) -> dict[str, str] | None:
    tone_key = (tone or "professional").strip().lower()
    if tone_key not in REWRITE_TONES:
        tone_key = "professional"
    tone_hint = REWRITE_TONES[tone_key]
    lang_hint = ""
    if language:
        lang_hint = f" Keep the output language as {LANG_NAMES.get(language, language)}."
    system = (
        "You rewrite internal elphen company content. "
        "Preserve HTML structure and tags. Improve clarity and tone only — "
        "do not invent facts, numbers, names, or claims. "
        "Return valid JSON with keys title and content only."
    )
    user = (
        f"Rewrite the article with a {tone_hint}.{lang_hint}\n\n"
        f"TITLE:\n{title}\n\nCONTENT_HTML:\n{content}"
    )
    raw = _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=2500,
    )
    if not raw:
        return None
    parsed = extract_json_object(raw)
    if not parsed:
        return None
    next_title = str(parsed.get("title", "")).strip()
    next_content = str(parsed.get("content", "")).strip()
    if not next_title and not next_content:
        return None
    return {
        "title": next_title or title,
        "content": next_content or content,
        "tone": tone_key,
    }


def draft_article_from_notes(
    *,
    notes: str,
    language: str = "de",
    title_hint: str = "",
) -> dict[str, str] | None:
    lang_name = LANG_NAMES.get(language, language)
    cleaned = " ".join((notes or "").split())
    if not cleaned:
        return None
    system = (
        "You draft internal elphen articles from editor notes. "
        "Write factual, neutral content suitable for employees. "
        "Do not invent metrics, customers, or approvals that are not in the notes. "
        "Return valid JSON with keys title and content. "
        "content must be simple HTML using only <p>, <ul>, <ol>, <li>, <strong>, <em>, <h2>, <h3>."
    )
    hint = f"\nPreferred title hint: {title_hint.strip()}" if title_hint.strip() else ""
    user = (
        f"Language: {lang_name}.{hint}\n\n"
        f"NOTES:\n{cleaned[:8000]}\n\n"
        "Produce a short ready-to-edit article draft."
    )
    raw = _chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=2000,
    )
    if not raw:
        return None
    parsed = extract_json_object(raw)
    if not parsed:
        return None
    next_title = str(parsed.get("title", "")).strip()
    next_content = str(parsed.get("content", "")).strip()
    if not next_title and not next_content:
        return None
    if next_content and not next_content.lstrip().startswith("<"):
        next_content = f"<p>{next_content}</p>"
    return {
        "title": next_title or (title_hint.strip() or "Draft"),
        "content": next_content or "<p></p>",
        "language": language,
    }


def suggest_follow_up_queries(question: str, results: list[SearchResult], language: str = "de") -> list[str]:
    if not ai_configured():
        titles = [item.title for item in results[:3] if item.title]
        return titles

    titles = ", ".join(item.title for item in results[:5])
    prompt = (
        f"Given question '{question}' and result titles [{titles}], "
        f"suggest 3 short follow-up search queries in {language}. "
        'Return JSON array of strings only, e.g. ["query1","query2"].'
    )
    raw = _chat_completion(
        [
            {"role": "system", "content": "Return valid JSON array of strings only."},
            {"role": "user", "content": prompt},
        ],
        max_tokens=120,
    )
    if not raw:
        return []
    parsed = extract_json_array(raw)
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()][:3]
