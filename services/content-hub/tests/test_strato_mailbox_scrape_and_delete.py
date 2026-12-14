from __future__ import annotations

import asyncio

from playwright.async_api import async_playwright

from app.strato_automation_service import _delete_mailbox, _scrape_mailbox_rows

# _scrape_mailbox_rows() is explicitly UNVERIFIED against a live Strato
# account (see its docstring in strato_automation_service.py) - nobody has
# inspected the real mailbox-listing DOM yet. These tests only pin down the
# best-effort behavior documented there (table first, generic list/card
# fallback second) against synthetic fixtures, the same way
# test_wordpress_install_dialog.py pins down _select_domain()/
# _fill_site_title_if_empty() without a live account.

TABLE_LISTING_HTML = """
<html><body>
  <h1>E-Mail-Verwaltung</h1>
  <table>
    <thead><tr><th>E-Mail-Adresse</th><th>Belegter Speicher</th></tr></thead>
    <tbody>
      <tr><td>christoph.hiemer@carbonauten.com</td><td>120 MB von 2 GB</td></tr>
      <tr><td>torsten.becker@carbonauten.com</td><td>40 MB von 2 GB</td></tr>
    </tbody>
  </table>
</body></html>
"""

LIST_CARD_LISTING_HTML = """
<html><body>
  <h1>E-Mail-Verwaltung</h1>
  <ul>
    <li>christoph.hiemer@carbonauten.com - 120 MB von 2 GB</li>
    <li>torsten.becker@carbonauten.com - 40 MB von 2 GB</li>
  </ul>
</body></html>
"""

EMPTY_LISTING_HTML = "<html><body><h1>E-Mail-Verwaltung</h1><p>Noch keine Postfächer.</p></body></html>"


async def _run_scrape(html: str) -> list[dict]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(html)
            return await _scrape_mailbox_rows(page)
        finally:
            await browser.close()


def test_scrape_mailbox_rows_reads_a_table_when_present():
    result = asyncio.run(_run_scrape(TABLE_LISTING_HTML))
    emails = [row["email"] for row in result]
    assert emails == ["christoph.hiemer@carbonauten.com", "torsten.becker@carbonauten.com"]


def test_scrape_mailbox_rows_falls_back_to_a_list_when_no_table_matches():
    result = asyncio.run(_run_scrape(LIST_CARD_LISTING_HTML))
    emails = {row["email"] for row in result}
    assert emails == {"christoph.hiemer@carbonauten.com", "torsten.becker@carbonauten.com"}


def test_scrape_mailbox_rows_returns_empty_list_without_raising_when_nothing_matches():
    result = asyncio.run(_run_scrape(EMPTY_LISTING_HTML))
    assert result == []


# _delete_mailbox() is explicitly UNVERIFIED AND DESTRUCTIVE (see its
# docstring) - nobody has driven this flow against a live or even a
# disposable/test Strato account, by design, since doing so would require
# clicking a real final "confirm delete" action. This test only pins down
# the best-effort click chain (row -> delete control -> confirmation
# dialog) against a synthetic fixture that was never observed live, the
# same way the rest of this file tests scraping - it proves the code runs
# the chain it claims to, not that the chain matches Strato's real DOM.
DELETE_FLOW_HTML = """
<html><body>
  <a data-piwik-name="EMailManagement" onclick="return false;">E-Mail-Verwaltung</a>
  <h1>E-Mail-Verwaltung</h1>
  <div id="row">sales@carbonauten.com</div>
  <div id="detail" style="display:none">
    <button id="delete-btn">Postfach löschen</button>
  </div>
  <div id="confirm-dialog" style="display:none">
    <button id="confirm-btn">Endgültig löschen</button>
  </div>
  <div id="deleted-marker" style="display:none">Postfach gelöscht</div>
  <script>
    document.getElementById('row').addEventListener('click', () => {
      document.getElementById('detail').style.display = 'block';
    });
    document.getElementById('delete-btn').addEventListener('click', () => {
      document.getElementById('confirm-dialog').style.display = 'block';
    });
    document.getElementById('confirm-btn').addEventListener('click', () => {
      document.getElementById('deleted-marker').style.display = 'block';
      window.deleteConfirmed = true;
    });
  </script>
</body></html>
"""


def test_delete_mailbox_clicks_row_then_delete_then_confirm():
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(DELETE_FLOW_HTML)
                await _delete_mailbox(page, email_address="sales@carbonauten.com")
                assert await page.evaluate("window.deleteConfirmed") is True
            finally:
                await browser.close()

    asyncio.run(_run())
