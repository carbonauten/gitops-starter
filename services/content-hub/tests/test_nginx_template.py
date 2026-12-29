"""Guards for deploy/nginx.conf.template - the nginx in front of uvicorn in
the Railway image. Only paths with their own `location` block reach the
backend; everything else is answered with the SPA's index.html."""

import re
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "deploy" / "nginx.conf.template"


def _location_block(prefix: str) -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    match = re.search(r"location\s+" + re.escape(prefix) + r"\s*\{(?P<body>[^}]*)\}", text)
    assert match, f"no `location {prefix}` block in nginx.conf.template"
    return match.group("body")


def test_wopi_requests_are_proxied_to_the_backend():
    # Collabora calls /wopi/files/<id> server-to-server; served as SPA HTML it
    # fails with "Unauthorized WOPI host" in the LibreOffice editor.
    body = _location_block("/wopi/")
    assert "proxy_pass http://127.0.0.1:8000;" in body
    # PutFile uploads the whole document.
    assert "client_max_body_size 300m;" in body


def test_api_requests_are_proxied_to_the_backend():
    assert "proxy_pass http://127.0.0.1:8000;" in _location_block("/api/")
