from __future__ import annotations

from unittest.mock import patch

from app.ai_service import extract_json_array, extract_json_object


def test_extract_json_object_handles_nested_braces_and_preamble():
    raw = (
        'Sure, here is the result:\n'
        '{"title": "Hello {world}", "content": "<p>A}B</p>"}\n'
        'Hope that helps!'
    )
    parsed = extract_json_object(raw)
    assert parsed is not None
    assert parsed["title"] == "Hello {world}"
    assert parsed["content"] == "<p>A}B</p>"


def test_extract_json_object_from_fenced_block():
    raw = '```json\n{"title": "T", "content": "<p>x {y}</p>"}\n```'
    parsed = extract_json_object(raw)
    assert parsed == {"title": "T", "content": "<p>x {y}</p>"}


def test_extract_json_array_ignores_trailing_noise():
    raw = 'Suggestions: ["one", "two", "three"] thanks'
    parsed = extract_json_array(raw)
    assert parsed == ["one", "two", "three"]


def test_translate_parses_nested_json_from_model(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()
    model_raw = (
        'Here you go:\n'
        '{"title": "Note {1}", "content": "<p>Use } carefully</p>"}\n'
        'done'
    )
    with patch("app.ai_service._chat_completion", return_value=model_raw):
        from app.ai_service import translate_article

        result = translate_article(
            title="Notiz",
            content="<p>alt</p>",
            target_language="en",
        )
    assert result is not None
    assert result["title"] == "Note {1}"
    assert "carefully" in result["content"]
    get_settings.cache_clear()


def test_ai_status_without_keys(auth_client):
    response = auth_client.get("/api/ai/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["available"] is False
    assert payload["assistant_name"] == "Ask elphen"
    assert "translate" in payload["features"]
    assert "rewrite" in payload["features"]
    assert "draft_from_notes" in payload["features"]
    assert "m365_directory" in payload["features"]


def test_translate_requires_ai(auth_client):
    response = auth_client.post(
        "/api/ai/translate",
        json={
            "title": "Hallo",
            "content": "<p>Welt</p>",
            "target_language": "en",
        },
    )
    assert response.status_code == 503


def test_translate_with_mocked_ai(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()

    mocked = {
        "title": "Hello",
        "content": "<p>World</p>",
        "target_language": "en",
    }
    with patch("app.routes.ai.translate_article", return_value=mocked):
        response = auth_client.post(
            "/api/ai/translate",
            json={
                "title": "Hallo",
                "content": "<p>Welt</p>",
                "target_language": "en",
            },
        )
    assert response.status_code == 200
    assert response.json()["translation"]["title"] == "Hello"
    get_settings.cache_clear()


def test_summarize_with_mocked_ai(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()

    with patch("app.routes.ai.summarize_article", return_value="- Point one\n- Point two"):
        response = auth_client.post(
            "/api/ai/summarize",
            json={
                "title": "Weekly Update",
                "content": "<p>Production ramp-up in China</p>",
                "language": "en",
            },
        )
    assert response.status_code == 200
    assert "Point one" in response.json()["summary"]
    get_settings.cache_clear()


def test_rewrite_with_mocked_ai(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()

    mocked = {
        "title": "China kiln update",
        "content": "<p>The new kiln is online.</p>",
        "tone": "concise",
    }
    with patch("app.routes.ai.rewrite_article", return_value=mocked):
        response = auth_client.post(
            "/api/ai/rewrite",
            json={
                "title": "Update China Ofen",
                "content": "<p>Neuer Ofen ist online gegangen und läuft gut.</p>",
                "tone": "concise",
                "language": "en",
            },
        )
    assert response.status_code == 200
    assert response.json()["rewrite"]["tone"] == "concise"
    assert "kiln" in response.json()["rewrite"]["title"].lower()
    get_settings.cache_clear()


def test_draft_from_notes_with_mocked_ai(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()

    mocked = {
        "title": "Weekly ops note",
        "content": "<p>Kiln online.</p><ul><li>ISO audit next week</li></ul>",
        "language": "en",
    }
    with patch("app.routes.ai.draft_article_from_notes", return_value=mocked):
        response = auth_client.post(
            "/api/ai/draft-from-notes",
            json={
                "notes": "- kiln online\n- ISO audit next week",
                "language": "en",
                "title_hint": "Ops",
            },
        )
    assert response.status_code == 200
    assert response.json()["draft"]["title"] == "Weekly ops note"
    assert "<ul>" in response.json()["draft"]["content"]
    get_settings.cache_clear()


def test_rewrite_rejects_invalid_tone(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()
    response = auth_client.post(
        "/api/ai/rewrite",
        json={"title": "A", "content": "<p>B</p>", "tone": "sarcastic"},
    )
    assert response.status_code == 422
    get_settings.cache_clear()


def test_viewer_cannot_call_ai_write_endpoints(viewer_auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from app.config import get_settings

    get_settings.cache_clear()
    for path, body in (
        ("/api/ai/translate", {"title": "A", "content": "<p>B</p>", "target_language": "en"}),
        ("/api/ai/summarize", {"title": "A", "content": "<p>B</p>", "language": "en"}),
        ("/api/ai/rewrite", {"title": "A", "content": "<p>B</p>", "tone": "concise"}),
        ("/api/ai/draft-from-notes", {"notes": "- one", "language": "en"}),
    ):
        response = viewer_auth_client.post(path, json=body)
        assert response.status_code == 403, path
    get_settings.cache_clear()


def test_search_ask_includes_assistant_name(auth_client):
    auth_client.post("/api/articles", json={"title": "Biochar Update", "content": "New kiln online"})
    response = auth_client.post(
        "/api/search/ask",
        json={"question": "biochar kiln status", "language": "en"},
    )
    assert response.status_code == 200
    assert response.json()["assistant_name"] == "Ask elphen"


def test_resolve_ask_model_prefers_requested_when_available(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("XAI_API_KEY", "xai-test")
    monkeypatch.setenv("ASK_DEFAULT_MODEL", "gpt")
    from app.ai_service import available_ask_models, resolve_ask_model
    from app.config import get_settings

    get_settings.cache_clear()
    assert available_ask_models() == ["gpt", "grok"]
    assert resolve_ask_model("grok") == "grok"
    assert resolve_ask_model(None) == "gpt"
    assert resolve_ask_model("unknown") == "gpt"
    get_settings.cache_clear()


def test_search_ask_passes_model_to_answer(auth_client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("XAI_API_KEY", "xai-test")
    from app.config import get_settings

    get_settings.cache_clear()
    auth_client.post("/api/articles", json={"title": "Biochar Update", "content": "New kiln online"})
    seen: dict[str, str | None] = {"model": None}

    def fake_answer(question, results, *, language="de", enriched_context=None, model=None):
        seen["model"] = model
        return "Answer from selected model"

    with patch("app.routes.search.expand_search_query", return_value="biochar"), patch(
        "app.routes.search.generate_search_answer", side_effect=fake_answer
    ):
        response = auth_client.post(
            "/api/search/ask",
            json={"question": "biochar kiln status", "language": "en", "model": "grok"},
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["model"] == "grok"
    assert "grok" in payload["available_models"]
    assert seen["model"] == "grok"
    get_settings.cache_clear()


def test_search_suggestions_lists_available_models(auth_client, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    from app.config import get_settings

    get_settings.cache_clear()
    response = auth_client.get("/api/search/suggestions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ai_available"] is True
    assert payload["available_models"] == ["grok"]
    assert payload["default_model"] == "grok"
    get_settings.cache_clear()
