import json

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
ORIGIN = "https://elphen.ag"


def _hit(client, payload=None, origin=ORIGIN, ua=UA):
    body = json.dumps(payload or {"path": "/projekte/", "lang": "de-DE", "referrer": "https://www.google.com/"})
    headers = {"content-type": "text/plain;charset=UTF-8", "user-agent": ua}
    if origin:
        headers["origin"] = origin
    return client.post("/api/analytics/pageview", content=body, headers=headers)


def test_pageview_is_public_and_counted(client, auth_client):
    assert _hit(client).status_code == 204
    assert _hit(client, {"path": "/", "lang": "en", "referrer": "https://elphen.ag/x"}).status_code == 204

    data = auth_client.get("/api/analytics/website?days=7").json()["website"]
    assert data["views"] == 2
    assert data["visitors"] == 1  # same ip+ua within one day
    assert {p["key"] for p in data["top_pages"]} == {"/projekte/", "/"}
    assert {l["key"] for l in data["by_lang"]} == {"de", "en"}
    refs = {r["key"] for r in data["top_referrers"]}
    assert refs == {"google.com", "direct"}  # own-site referrer is not a source
    assert data["sites"] == ["elphen.ag"]


def test_pageview_ignores_foreign_origin_bots_and_garbage(client, auth_client):
    assert _hit(client, origin="https://evil.example").status_code == 204
    assert _hit(client, origin=None).status_code == 204
    assert _hit(client, ua="Googlebot/2.1").status_code == 204
    assert _hit(client, {"path": "/wp-admin/x"}).status_code == 204
    r = client.post("/api/analytics/pageview", content="not json", headers={"origin": ORIGIN, "user-agent": UA})
    assert r.status_code == 204
    assert auth_client.get("/api/analytics/website").json()["website"]["views"] == 0


def test_website_overview_requires_auth(client):
    assert client.get("/api/analytics/website").status_code == 401


def test_nothing_personal_is_stored(client):
    _hit(client)
    from app.database import WebsitePageView, _SessionLocal

    db = _SessionLocal()
    try:
        row = db.query(WebsitePageView).one()
        assert len(row.visitor_hash) == 64
        stored = " ".join(str(getattr(row, c.name)) for c in WebsitePageView.__table__.columns)
        assert "Mozilla" not in stored and "127.0.0.1" not in stored and "testclient" not in stored
    finally:
        db.close()
