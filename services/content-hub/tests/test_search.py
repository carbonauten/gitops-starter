import pytest


def test_search_returns_grouped_counts(auth_client):
    auth_client.post("/api/articles", json={"title": "Weekly Update", "content": "Production news"})
    auth_client.post(
        "/api/certificates",
        json={
            "name": "ISO 9001",
            "category": "compliance",
            "issuer": "TÜV",
            "valid_from": "2025-01-01",
            "valid_to": "2026-12-31",
            "responsible_name": "QA",
            "responsible_email": "qa@example.com",
        },
    )

    response = auth_client.get("/api/search", params={"q": "ISO"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["counts"]["certificate"] >= 1
    assert any(item["type"] == "certificate" for item in payload["results"])
    assert "ai_available" in payload


def test_search_type_filter(auth_client):
    auth_client.post("/api/articles", json={"title": "Filter Article", "content": "UniqueAlphaContent"})
    auth_client.post(
        "/api/certificates",
        json={
            "name": "UniqueAlphaCert",
            "category": "ssl",
            "issuer": "CA",
            "valid_from": "2025-01-01",
            "valid_to": "2026-12-31",
            "responsible_name": "Ops",
            "responsible_email": "ops@example.com",
        },
    )

    response = auth_client.get("/api/search", params={"q": "UniqueAlpha", "type": "article"})
    assert response.status_code == 200
    payload = response.json()
    assert all(item["type"] == "article" for item in payload["results"])


def test_search_suggestions(auth_client):
    auth_client.post("/api/articles", json={"title": "Suggestion Title", "content": "Body"})
    response = auth_client.get("/api/search/suggestions")
    assert response.status_code == 200
    assert "Suggestion Title" in response.json()["suggestions"]


def test_search_ask_keyword_mode(auth_client):
    auth_client.post("/api/articles", json={"title": "Ask Target", "content": "Answer lives here"})
    response = auth_client.post(
        "/api/search/ask",
        json={"question": "Where is the answer?", "language": "en"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] in {"keyword", "ai"}
    assert payload["answer"]
    assert any(item["title"] == "Ask Target" for item in payload["results"])


def test_search_ask_lists_certificates_for_inventory_question(auth_client):
    auth_client.post(
        "/api/certificates",
        json={
            "name": "ISO 14001",
            "category": "compliance",
            "issuer": "TÜV",
            "valid_from": "2025-01-01",
            "valid_to": "2027-01-01",
            "responsible_name": "QA",
            "responsible_email": "qa@example.com",
        },
    )
    response = auth_client.post(
        "/api/search/ask",
        json={"question": "welche zertifikate gibt es?", "language": "de"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["counts"]["certificate"] >= 1
    assert any(item["title"] == "ISO 14001" for item in payload["results"])
    assert payload["answer"]
    assert "ISO 14001" in payload["answer"]


def test_search_matches_individual_terms(auth_client):
    auth_client.post(
        "/api/certificates",
        json={
            "name": "Produktzertifikat Alpha",
            "category": "product",
            "issuer": "Lab",
            "valid_from": "2025-01-01",
            "valid_to": "2026-06-01",
            "responsible_name": "QA",
            "responsible_email": "qa@example.com",
        },
    )
    response = auth_client.get("/api/search", params={"q": "zertifikate produkt"})
    assert response.status_code == 200
    assert any(item["title"] == "Produktzertifikat Alpha" for item in response.json()["results"])


def test_search_snippets_strip_email_headers(auth_client):
    auth_client.post(
        "/api/articles",
        json={
            "title": "Re: Fw: Information for Carbonauten India Ltd.",
            "content": (
                "Von: Ralla Rajeev <ralla@example.com>; "
                "An: Nikhil Gunza <nikhil@example.com>; "
                "Datum: 2026-09-14; "
                "Betreff: Re: Fw: Information\n\n"
                "Der CO2 Ausstoss sinkt durch unsere Pflanzenkohle in Indien."
            ),
        },
    )
    response = auth_client.get("/api/search", params={"q": "CO2 Ausstoss"})
    assert response.status_code == 200
    match = next(
        item
        for item in response.json()["results"]
        if item["title"] == "Re: Fw: Information for Carbonauten India Ltd."
    )
    snippet = match["snippet"] or ""
    assert "Pflanzenkohle" in snippet
    assert "Von:" not in snippet
    assert "ralla@example.com" not in snippet
    assert "Betreff:" not in snippet


def test_clean_text_strips_email_chrome():
    from app.search_service import _clean_text

    cleaned = _clean_text(
        "From: Ada <ada@example.com>\nSubject: Hello\n\nCO2 reduction with biocarbon works."
    )
    assert "CO2 reduction with biocarbon works." in cleaned
    assert "From:" not in cleaned
    assert "ada@example.com" not in cleaned


def test_search_ask_returns_clear_message_without_sources(auth_client):
    response = auth_client.post(
        "/api/search/ask",
        json={"question": "erkläre mir erneuerbare energien", "language": "de"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["answer"]
    assert "keine passenden Quellen" in payload["answer"]
    assert payload["results"] == []
