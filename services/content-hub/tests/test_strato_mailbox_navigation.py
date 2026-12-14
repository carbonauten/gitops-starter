from __future__ import annotations

import asyncio
import contextlib
import http.server
import threading

from playwright.async_api import async_playwright

from app.strato_automation_service import _open_email_management

# Regression test for a real live failure (confirmed via a live screenshot,
# 2026-11-24): this account's login lands on a single product's "STRATO
# WordPress Hosting Plus" overview page, not a global nav with a plain
# "E-Mail" link as originally guessed - that selector matched nothing, the
# click silently never happened, and _create_mailbox()'s own "Neu anlegen"
# click then failed with an unrelated-looking error two steps later. The
# actual entry point on that page is a content card labeled "E-Mails
# verwalten". The card's onclick swaps itself for an "E-Mail-Verwaltung"
# link (simulating the real two-step navigation) instead of using a real
# href, since this test has no server behind it to navigate to.
#
# This is now only a fallback path (see test_open_email_management_navigates_via_nav_link_href
# below for the primary, ground-truthed path) - it still matters for any
# account that lands somewhere the data-piwik-name="EMailManagement" nav
# hook isn't present, so it stays covered here unchanged.
PRODUCT_OVERVIEW_HTML = """
<html><body>
  <a href="#" id="email-card" onclick="
    window.emailCardClicked = true;
    this.remove();
    const link = document.createElement('a');
    link.href = '#';
    link.textContent = 'E-Mail-Verwaltung';
    link.onclick = () => { window.managementLinkClicked = true; return false; };
    document.body.appendChild(link);
    return false;
  ">E-Mails verwalten</a>
</body></html>
"""


def test_open_email_management_clicks_card_then_management_link():
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(PRODUCT_OVERVIEW_HTML)
                await _open_email_management(page)
                assert await page.evaluate("window.emailCardClicked") is True
                assert await page.evaluate("window.managementLinkClicked") is True
            finally:
                await browser.close()

    asyncio.run(_run())


class _NavLinkPageHandler(http.server.BaseHTTPRequestHandler):
    """Tiny local-only HTTP server (no internet access) standing in for the
    Strato panel, so the real "read the href, then page.goto() it directly"
    code path (preferred over .click() for elements that aren't reliably
    "interactable" on this panel) can be exercised against a real
    navigation instead of a synthetic in-page DOM mutation."""

    def do_GET(self) -> None:  # noqa: N802 - required method name
        if self.path == "/email-management":
            body = b"<html><body><h1>E-Mail-Verwaltung</h1></body></html>"
        else:
            body = (
                f'<html><body><a data-piwik-name="EMailManagement" href="/email-management">'
                f"E-Mail-Verwaltung</a></body></html>"
            ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:  # noqa: D102 - silence test output
        pass


@contextlib.contextmanager
def _local_nav_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _NavLinkPageHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join()


def test_open_email_management_navigates_via_nav_link_href():
    # Confirmed via a live session (2026-12-14): the "E-Mail-Verwaltung"
    # nav link always carries data-piwik-name="EMailManagement" - this is
    # now the primary (ground-truthed) path, tried before the fallback
    # above.
    async def _run():
        with _local_nav_server() as port:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=True)
                try:
                    page = await browser.new_page()
                    await page.goto(f"http://127.0.0.1:{port}/", wait_until="load")
                    await _open_email_management(page)
                    assert "/email-management" in page.url
                    assert await page.get_by_text("E-Mail-Verwaltung").count() > 0
                finally:
                    await browser.close()

    asyncio.run(_run())


def test_open_email_management_clicks_nav_link_when_no_href_present():
    # Defensive fallback within the primary path itself: if the nav hook is
    # present but (unlike the live session) has no href for some reason,
    # fall back to a plain .click() instead of skipping navigation.
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(
                    f'<html><body><a data-piwik-name="EMailManagement" onclick="window.navClicked = true; '
                    f'return false;">E-Mail-Verwaltung</a></body></html>'
                )
                await _open_email_management(page)
                assert await page.evaluate("window.navClicked") is True
            finally:
                await browser.close()

    asyncio.run(_run())
