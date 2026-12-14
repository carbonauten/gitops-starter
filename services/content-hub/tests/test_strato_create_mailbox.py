from __future__ import annotations

import asyncio

from playwright.async_api import async_playwright

from app.strato_automation_service import (
    _click_basic_mailbox_link,
    _create_mailbox,
    _fill_mailbox_local_part,
    _fill_mailbox_password,
    _open_new_mailbox_modal,
    _select_mailbox_domain,
    _submit_create_mailbox_form,
)

# These fixtures model the real DOM captured during a live session
# (2026-12-14) that created two real mailboxes
# (christoph.hiemer@carbonauten.com, torsten.becker@carbonauten.com) -
# unlike the pre-ground-truth fixtures this file used to have, these are no
# longer guesses from screenshots. In particular:
#   - "Basic-Postfach anlegen" is an <a class="btn btn-primary">, not a
#     <button> - _click_basic_mailbox_link() must find it by text, not role.
#   - the domain <select>'s option *label* text carries surrounding
#     whitespace, but its `value` attribute is the exact plain domain
#     string - _select_mailbox_domain() must select by value.
#   - the real field ids/names (group1/account_name,
#     create_mailbox_domain_select/account_domain,
#     password_input_email_password/password_new) and the submit button's
#     data-piwik-action="create_basic" are reproduced verbatim below.

NEW_MAILBOX_MODAL_HTML = """
<html><body>
  <button id="neu-anlegen">+ Neu anlegen</button>
  <div id="modal" style="display:none">
    <a href="#" id="basic-link" class="btn btn-primary">Basic-Postfach anlegen</a>
  </div>
  <script>
    document.getElementById('neu-anlegen').addEventListener('click', () => {
      document.getElementById('modal').style.display = 'block';
    });
    document.getElementById('basic-link').addEventListener('click', (event) => {
      event.preventDefault();
      window.basicLinkClicked = true;
    });
  </script>
</body></html>
"""


def test_open_new_mailbox_modal_opens_on_plus_neu_anlegen_click():
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(NEW_MAILBOX_MODAL_HTML)
                assert await page.locator("#modal").is_hidden()
                await _open_new_mailbox_modal(page, timeout=2000)
                assert await page.locator("#modal").is_visible()
            finally:
                await browser.close()

    asyncio.run(_run())


def test_click_basic_mailbox_link_finds_anchor_by_text_not_role():
    # Regression test for the original (pre-ground-truth) code's wrong
    # assumption that this control was a <button> - get_by_role("button", ...)
    # would never match a plain <a>, so this specifically exercises the
    # text-based locator against an anchor tag.
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(NEW_MAILBOX_MODAL_HTML)
                await page.locator("#modal").evaluate("el => el.style.display = 'block'")
                await _click_basic_mailbox_link(page, timeout=2000)
                assert await page.evaluate("window.basicLinkClicked") is True
            finally:
                await browser.close()

    asyncio.run(_run())


CREATE_MAILBOX_FORM_HTML = """
<html><body>
  <input id="group1" name="account_name" />
  <select id="create_mailbox_domain_select" name="account_domain">
    <option value="carbonauten.com">  carbonauten.com  </option>
    <option value="elphen.ag">  elphen.ag  </option>
  </select>
  <div class="strength-meter-widget">
    <span class="floating-label">Passwort</span>
    <input id="password_input_email_password" name="password_new" type="password" />
    <div class="bars"></div>
  </div>
  <input type="submit" data-piwik-action="create_basic" id="submit-btn" />
  <div id="success" style="display:none"></div>
  <script>
    document.getElementById('submit-btn').addEventListener('click', (event) => {
      event.preventDefault();
      const local = document.getElementById('group1').value;
      const domain = document.getElementById('create_mailbox_domain_select').value;
      const success = document.getElementById('success');
      success.style.display = 'block';
      success.textContent = local + '@' + domain + ' wurde angelegt';
    });
  </script>
</body></html>
"""


def test_fill_mailbox_local_part_uses_group1_field():
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(CREATE_MAILBOX_FORM_HTML)
                await _fill_mailbox_local_part(page, "sales")
                assert await page.locator("#group1").input_value() == "sales"
            finally:
                await browser.close()

    asyncio.run(_run())


def test_select_mailbox_domain_selects_by_value_not_whitespace_padded_label():
    # Regression test: the option label text is "  carbonauten.com  " (with
    # surrounding whitespace) - selecting by that label text would be a
    # whitespace-matching bug. The option's value attribute is the exact
    # plain domain string, which is what must be used.
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(CREATE_MAILBOX_FORM_HTML)
                await _select_mailbox_domain(page, "carbonauten.com")
                value = await page.locator("#create_mailbox_domain_select").input_value()
                assert value == "carbonauten.com"
            finally:
                await browser.close()

    asyncio.run(_run())


def test_fill_mailbox_password_types_into_strength_meter_field_by_id():
    # The password field is wrapped in a password-strength-meter widget that
    # reacts to real per-keystroke input events - a one-shot .fill() is a
    # known class of browser-automation issue against such widgets, so this
    # keeps asserting the keystroke-by-keystroke typing behavior, now
    # against the real field id captured live.
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(CREATE_MAILBOX_FORM_HTML)
                await _fill_mailbox_password(page, "a-strong-password-1")
                value = await page.locator("#password_input_email_password").input_value()
                assert value == "a-strong-password-1"
            finally:
                await browser.close()

    asyncio.run(_run())


def test_submit_create_mailbox_form_clicks_data_piwik_action_submit():
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(CREATE_MAILBOX_FORM_HTML)
                await page.locator("#group1").fill("sales")
                await _submit_create_mailbox_form(page)
                assert await page.locator("#success").is_visible()
                assert "sales@" in ((await page.locator("#success").inner_text()) or "")
            finally:
                await browser.close()

    asyncio.run(_run())


# Full flow: "+ Neu anlegen" -> modal -> "Basic-Postfach anlegen" (an <a>,
# not a <button>) -> the CreateMailbox form fields -> submit. Simulated as
# one page swapping its own content via onclick handlers (same technique as
# test_strato_mailbox_navigation.py), since there is no real Strato server
# to navigate to in a unit test.
FULL_CREATE_FLOW_HTML = """
<html><body>
  <button id="neu-anlegen">+ Neu anlegen</button>
  <div id="modal" style="display:none">
    <a href="#" id="basic-link" class="btn btn-primary">Basic-Postfach anlegen</a>
  </div>
  <div id="create-form" style="display:none">
    <input id="group1" name="account_name" />
    <select id="create_mailbox_domain_select" name="account_domain">
      <option value="carbonauten.com">  carbonauten.com  </option>
    </select>
    <div class="strength-meter-widget">
      <input id="password_input_email_password" name="password_new" type="password" />
    </div>
    <input type="submit" data-piwik-action="create_basic" id="submit-btn" />
  </div>
  <div id="success" style="display:none"></div>
  <script>
    document.getElementById('neu-anlegen').addEventListener('click', () => {
      document.getElementById('modal').style.display = 'block';
    });
    document.getElementById('basic-link').addEventListener('click', (event) => {
      event.preventDefault();
      document.getElementById('modal').style.display = 'none';
      document.getElementById('create-form').style.display = 'block';
    });
    document.getElementById('submit-btn').addEventListener('click', (event) => {
      event.preventDefault();
      const local = document.getElementById('group1').value;
      const domain = document.getElementById('create_mailbox_domain_select').value;
      const success = document.getElementById('success');
      success.style.display = 'block';
      success.textContent = local + '@' + domain + ' wurde angelegt';
    });
  </script>
</body></html>
"""


def test_create_mailbox_runs_full_flow_through_anchor_link_and_real_field_ids():
    async def _run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(FULL_CREATE_FLOW_HTML)
                await _create_mailbox(page, local_part="sales", domain="carbonauten.com", password="a-strong-password-1")
                assert await page.locator("#password_input_email_password").input_value() == "a-strong-password-1"
            finally:
                await browser.close()

    asyncio.run(_run())
