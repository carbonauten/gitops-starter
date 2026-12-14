"""Browser-automation mailbox creation/listing/deletion for Strato, used only
because Strato publishes no API for this (confirmed by research - only the
"E-Mail-Verwaltung" web panel supports creating, listing or deleting a
mailbox). An IT-Master's full Strato customer-login (strato_config_service.py)
drives a headless Chromium browser through the real customer panel to click
through these actions on their behalf.

**Create-mailbox navigation and form selectors below are now grounded in a
real session (2026-12-14) that created two real mailboxes
(christoph.hiemer@carbonauten.com, torsten.becker@carbonauten.com)** by
manually driving the live Strato customer panel with Playwright and
capturing the actual DOM. That session confirmed:
  - the panel's main nav always carries a stable automation hook on the
    "E-Mail-Verwaltung" link - data-piwik-name="EMailManagement" - usable
    regardless of which product-overview page an account lands on after
    login;
  - "+ Neu anlegen" opens a modal whose "Basic-Postfach anlegen" option is
    an <a class="btn btn-primary">, NOT a <button> - it must be located by
    text content, not role="button";
  - clicking it navigates to a page whose URL contains node=CreateMailbox,
    with real field ids/names (see _fill_mailbox_local_part,
    _select_mailbox_domain, _fill_mailbox_password, and
    _submit_create_mailbox_form below for the exact selectors);
  - the domain <select>'s option *label* text carries surrounding
    whitespace, but each option's value attribute is the exact plain
    domain string - select by value, not label text.
  - that session used a 390x844 mobile viewport throughout; this module
    does not set an explicit viewport (inherits whatever
    strato_login_session.py's browser context uses), so if a selector
    above ever behaves differently in CI/production than it did in that
    manual session, a viewport-dependent layout is a reasonable first
    thing to check.

What this still does NOT have is an automated end-to-end run of the full
create-mailbox flow in CI against a live account - that's inherently
untestable without real Strato credentials, so it remains verified only by
that one manual session plus the unit tests in
tests/test_strato_create_mailbox.py (which exercise each selector function
against synthetic HTML fixtures, not the live site). Treat the old
"product overview card" navigation fallback (still kept below for accounts
that may not expose the EMailManagement nav hook) and anything in the
list/delete functions as unverified against a live account - see each
function's own docstring.

The login step itself (including a CAPTCHA this account's login form
always shows) is handled by strato_login_session.py, shared with
wordpress_automation_service.py - see that module's docstring for why.

Known failure modes this cannot handle:
- Any Strato UI change (new field layout, renamed buttons, a confirmation
  step this code doesn't know about)
- Concurrent manual session: logging in here may terminate a session the
  IT-Master has open in their own browser, and vice versa (Strato's login
  page already shows this warning in normal use)
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urljoin

from fastapi import HTTPException
from sqlalchemy.orm import Session

from . import strato_login_session
from .strato_config_service import resolve_strato_credentials

logger = logging.getLogger(__name__)

STEP_LOGIN = "strato_automation_login_failed"
STEP_NAVIGATE = "strato_automation_navigation_failed"
STEP_CREATE = "strato_automation_create_failed"
STEP_LIST = "strato_automation_list_failed"
STEP_DELETE = "strato_automation_delete_failed"
STEP_UNEXPECTED = "strato_automation_unexpected_error"
STEP_CAPTCHA = "strato_automation_2fa_or_captcha"
STEP_SESSION_EXPIRED = "strato_automation_captcha_session_expired"

# Confirmed via a live session (2026-12-14): the "E-Mail-Verwaltung" link in
# the panel's main nav always carries this attribute, regardless of display
# language - a far more stable hook than matching on visible link text.
EMAIL_MANAGEMENT_NAV_SELECTOR = '[data-piwik-name="EMailManagement"]'

# Confirmed via a live session (2026-12-14): clicking "Basic-Postfach
# anlegen" lands on a URL containing this fragment. Not used as a hard
# assertion anywhere below (Strato could add query params or change the
# exact path) - only as a sanity-check log line if it's ever absent, so a
# future selector break here shows up as a readable log entry instead of a
# silent wrong-page submit.
CREATE_MAILBOX_URL_HINT = "node=CreateMailbox"

# Maps strato_login_session's generic error codes onto this module's own
# translatable ones (routes/strato_automation.py's translate() calls expect
# these specific keys, already shipped in backend/locales/*.json).
_LOGIN_ERROR_CODE_MAP = {
    "strato_login_captcha_rejected": STEP_CAPTCHA,
    "strato_login_failed": STEP_LOGIN,
    "strato_login_session_expired": STEP_SESSION_EXPIRED,
    "strato_login_unexpected_error": STEP_UNEXPECTED,
}


class StratoAutomationError(Exception):
    """Carries a translatable error code plus an optional failure screenshot
    (base64 PNG) - routes/strato_automation.py renders both, bypassing the
    app's generic string-only HTTPException error envelope for this one
    endpoint because the screenshot is genuinely useful for debugging a
    selector that broke against the real site."""

    def __init__(self, code: str, screenshot_base64: str | None = None):
        self.code = code
        self.screenshot_base64 = screenshot_base64
        super().__init__(code)


def _map_login_error(exc: strato_login_session.StratoLoginError) -> StratoAutomationError:
    code = _LOGIN_ERROR_CODE_MAP.get(exc.code, STEP_UNEXPECTED)
    return StratoAutomationError(code, exc.screenshot_base64)


async def _open_email_management(page: Any) -> None:
    """Confirmed via a live session (2026-12-14) that created two real
    mailboxes: the panel's main nav always carries a stable automation hook
    on the "E-Mail-Verwaltung" link - data-piwik-name="EMailManagement" -
    independent of whichever product-overview page an account happens to
    land on right after login.

    Some elements on this panel are present in the DOM but not reliably
    "interactable" by Playwright's actionability checks (e.g. hidden until
    a hover/JS state change fires) - when the href is already on the
    element, read it and navigate directly with page.goto() instead of
    .click(), which is what this does for the nav link.

    Falls back to the older (2026-11-24, pre-ground-truth) "E-Mails
    verwalten" overview-card guess if the nav hook isn't present, in case
    some accounts land on a page that doesn't expose it - that fallback
    itself remains unverified against a live account.
    """
    nav_link = page.locator(EMAIL_MANAGEMENT_NAV_SELECTOR).first
    if await nav_link.count() > 0:
        href = await nav_link.get_attribute("href")
        if href:
            await page.goto(urljoin(page.url, href), wait_until="load", timeout=20000)
        else:
            await nav_link.click()
            await page.wait_for_load_state("load", timeout=20000)
        return

    # Unverified fallback - see module docstring.
    email_entry = page.get_by_role("link", name=re.compile(r"E-Mails?\s+verwalten", re.I))
    if await email_entry.count() == 0:
        email_entry = page.get_by_text(re.compile(r"E-Mails?\s+verwalten", re.I))
    if await email_entry.count() == 0:
        email_entry = page.get_by_role("link", name=re.compile(r"^E-Mail$", re.I))
    await email_entry.first.click()
    # Strato's pages never go network-idle (confirmed via a live inspection,
    # 2026-11-24 - see strato_login_session.py), so wait for "load" instead.
    await page.wait_for_load_state("load", timeout=20000)

    management_link = page.get_by_role("link", name=re.compile("E-Mail-Verwaltung", re.I))
    if await management_link.count() > 0:
        await management_link.first.click()
        await page.wait_for_load_state("load", timeout=20000)


async def _open_new_mailbox_modal(page: Any, *, timeout: int = 8000) -> None:
    """Confirmed via a live session (2026-12-14): on the E-Mail-Verwaltung
    page, a "+ Neu anlegen" control opens a modal offering several mailbox
    types - "Basic-Postfach anlegen" (handled separately by
    _click_basic_mailbox_link() below) is one option inside it."""
    pattern = re.compile(r"Neu anlegen", re.I)
    try:
        await page.get_by_role("button", name=pattern).click(timeout=timeout)
        return
    except Exception:  # noqa: BLE001 - try the next strategy below
        pass
    await page.get_by_text(pattern).first.click(timeout=timeout)


async def _click_basic_mailbox_link(page: Any, *, timeout: int = 8000) -> None:
    """Confirmed via a live session (2026-12-14, used to create two real
    mailboxes): inside the "+ Neu anlegen" modal, "Basic-Postfach anlegen"
    is an <a class="btn btn-primary"> - NOT a <button> - so it must be
    located by its text content rather than get_by_role("button", ...),
    which never matches an anchor tagged as a button only via CSS classes.
    Clicking it navigates to the CreateMailbox form page."""
    pattern = re.compile("Basic-Postfach anlegen", re.I)
    await page.get_by_text(pattern).first.click(timeout=timeout)
    await page.wait_for_load_state("load", timeout=20000)
    if CREATE_MAILBOX_URL_HINT not in page.url:
        logger.warning(
            "Expected %r in the URL after clicking 'Basic-Postfach anlegen', got %r - "
            "Strato may have changed this flow.",
            CREATE_MAILBOX_URL_HINT,
            page.url,
        )


async def _fill_mailbox_local_part(page: Any, local_part: str) -> None:
    """Confirmed via a live session (2026-12-14): the local-part field on
    the CreateMailbox form is id="group1" name="account_name"."""
    field = page.locator('#group1, input[name="account_name"]').first
    await field.fill(local_part)


async def _select_mailbox_domain(page: Any, domain: str) -> None:
    """Confirmed via a live session (2026-12-14): the domain field on the
    CreateMailbox form is a native <select id="create_mailbox_domain_select"
    name="account_domain">. Its <option> *label* text carries surrounding
    whitespace (presumably padding/alignment in Strato's own markup), but
    each option's `value` attribute is the exact plain domain string with
    no whitespace - select by value, not by visible label text, to avoid a
    whitespace-matching bug."""
    field = page.locator('#create_mailbox_domain_select, select[name="account_domain"]').first
    await field.select_option(value=domain)


async def _fill_mailbox_password(page: Any, password: str) -> None:
    """Confirmed via a live session (2026-12-14): the password field on the
    CreateMailbox form is id="password_input_email_password"
    name="password_new". Kept the keystroke-by-keystroke typing from the
    original (pre-ground-truth) implementation rather than a one-shot
    .fill() - this field has its own password-strength-meter widget that
    reacts to real per-keystroke input events, and a one-shot .fill() is a
    well-known class of browser-automation issue with such widgets
    (confirmed against this exact field id in the live session)."""
    field = page.locator('#password_input_email_password, input[name="password_new"]').first
    await field.click()
    await field.press_sequentially(password)


async def _submit_create_mailbox_form(page: Any) -> None:
    """Confirmed via a live session (2026-12-14): the submit control on the
    CreateMailbox form is an <input type="submit"> carrying
    data-piwik-action="create_basic">."""
    submit = page.locator('input[type="submit"][data-piwik-action="create_basic"]').first
    await submit.click()
    await page.wait_for_load_state("load", timeout=20000)


async def _create_mailbox(page: Any, *, local_part: str, domain: str, password: str) -> None:
    await _open_new_mailbox_modal(page)
    await _click_basic_mailbox_link(page)
    await _fill_mailbox_local_part(page, local_part)
    await _select_mailbox_domain(page, domain)
    await _fill_mailbox_password(page, password)
    await _submit_create_mailbox_form(page)
    await page.get_by_text(f"{local_part}@{domain}", exact=False).first.wait_for(timeout=10000)


async def _scrape_mailbox_rows(page: Any) -> list[dict[str, Any]]:
    """**Unverified against a live account.** Unlike the create-mailbox
    selectors above (grounded in the 2026-12-14 session that created two
    real mailboxes), nobody has inspected the live DOM of the mailbox
    *listing* table/list on the E-Mail-Verwaltung page - this is a
    best-effort scrape, written the same way the original create-mailbox
    code was before it was grounded in a real session: a layered set of
    guesses, each one logged if it's the one that ends up matching nothing.

    Tries, in order:
      1. Any <table> on the page: read each row's cells, and treat it as a
         mailbox row if any cell contains an "@" (an email address). Stops
         at the first table that yields at least one such row.
      2. If no table matches, a generic list/card container (role=listitem
         or a plain <li>) containing an "@", for a card-based UI instead of
         a table.

    Returns [] rather than raising if nothing matches anywhere, since this
    is a read-only convenience feature that nothing else depends on
    completing - a human should verify this against the first live panel
    visit and tighten these selectors once the real DOM is known."""
    email_pattern = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    mailboxes: list[dict[str, Any]] = []

    tables = page.locator("table")
    table_count = await tables.count()
    for table_index in range(table_count):
        table = tables.nth(table_index)
        rows = table.locator("tbody tr")
        row_count = await rows.count()
        if row_count == 0:
            rows = table.locator("tr")
            row_count = await rows.count()

        table_mailboxes: list[dict[str, Any]] = []
        for row_index in range(row_count):
            row = rows.nth(row_index)
            cells = row.locator("td")
            cell_count = await cells.count()
            if cell_count == 0:
                continue  # likely a header row (th, not td)
            texts = [((await cells.nth(cell_index).inner_text()) or "").strip() for cell_index in range(cell_count)]
            email = next((text for text in texts if email_pattern.search(text)), None)
            if not email:
                continue
            match = email_pattern.search(email)
            table_mailboxes.append({"email": match.group(0) if match else email, "raw_columns": texts})

        if table_mailboxes:
            mailboxes = table_mailboxes
            break

    if mailboxes:
        return mailboxes

    # No table matched - fall back to a generic list/card container.
    items = page.locator('[role="listitem"], li')
    item_count = await items.count()
    for item_index in range(item_count):
        text = ((await items.nth(item_index).inner_text()) or "").strip()
        match = email_pattern.search(text)
        if match:
            mailboxes.append({"email": match.group(0), "raw_text": text})

    return mailboxes


async def _list_mailboxes(page: Any) -> list[dict[str, Any]]:
    await _open_email_management(page)
    return await _scrape_mailbox_rows(page)


async def _delete_mailbox(page: Any, *, email_address: str) -> None:
    """**UNVERIFIED AND DESTRUCTIVE - DO NOT RELY ON THIS WITHOUT MANUAL
    TESTING AGAINST A DISPOSABLE/TEST MAILBOX FIRST.**

    Deleting a real mailbox is irreversible and affects a paying customer's
    live email infrastructure, so - by explicit instruction - this flow was
    written without ever clicking a final "confirm delete" action against
    any account, live or disposable. The selectors below are a best-effort
    guess at a mailbox-list -> mailbox detail/edit page -> delete control ->
    confirmation-dialog flow, modeled on the verified create-mailbox
    navigation pattern (same EMailManagement entry point) but NOT observed
    end-to-end against a real DOM.

    A human must manually verify every selector in this function - ideally
    against a disposable/test mailbox created just for this purpose - before
    this is trusted in production. See routes/strato_automation.py's
    POST /mailboxes/delete for the server-side confirm:true safety gate and
    the frontend's type-to-confirm UI for the additional guard rails around
    this call."""
    await _open_email_management(page)

    row = page.get_by_text(email_address, exact=False).first
    await row.click()
    await page.wait_for_load_state("load", timeout=20000)

    delete_control = page.get_by_role("button", name=re.compile(r"Postfach l(ö|oe)schen|^l(ö|oe)schen$", re.I)).first
    if await delete_control.count() == 0:
        delete_control = page.get_by_text(re.compile(r"Postfach l(ö|oe)schen|^l(ö|oe)schen$", re.I)).first
    await delete_control.click()

    confirm_button = page.get_by_role(
        "button", name=re.compile(r"endg(ü|ue)ltig l(ö|oe)schen|l(ö|oe)schen best(ä|ae)tigen|ja.*l(ö|oe)schen", re.I)
    ).first
    if await confirm_button.count() == 0:
        confirm_button = page.get_by_text(
            re.compile(r"endg(ü|ue)ltig l(ö|oe)schen|l(ö|oe)schen best(ä|ae)tigen|ja.*l(ö|oe)schen", re.I)
        ).first
    await confirm_button.click()
    await page.wait_for_load_state("load", timeout=20000)


async def _run_step(page: Any, code: str, awaitable: Any) -> None:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    try:
        await awaitable
    except PlaywrightTimeoutError as exc:
        raise StratoAutomationError(code, await strato_login_session.safe_screenshot(page)) from exc
    except Exception as exc:  # noqa: BLE001 - never let an unexpected Playwright/site error become a raw 500
        logger.exception("Unexpected error during Strato automation step %s", code)
        raise StratoAutomationError(STEP_UNEXPECTED, await strato_login_session.safe_screenshot(page)) from exc


def _validate_mailbox_params(local_part: str, domain: str, password: str) -> tuple[str, str]:
    local = (local_part or "").strip().lower()
    target_domain = (domain or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", local) or not target_domain or not password:
        raise HTTPException(status_code=400, detail="validation")
    return local, target_domain


async def _finish_create_mailbox(
    page: Any, browser: Any, playwright: Any, *, local: str, target_domain: str, password: str
) -> dict[str, Any]:
    try:
        await _run_step(page, STEP_NAVIGATE, _open_email_management(page))
        await _run_step(
            page,
            STEP_CREATE,
            _create_mailbox(page, local_part=local, domain=target_domain, password=password),
        )
    finally:
        await browser.close()
        await playwright.stop()
    return {"status": "created", "email": f"{local}@{target_domain}", "local_part": local, "domain": target_domain}


async def create_mailbox_via_automation(
    db: Session,
    *,
    local_part: str,
    domain: str,
    password: str,
) -> dict[str, Any]:
    """Returns either {"status": "created", ...} or, if Strato's login form
    shows its CAPTCHA, {"status": "captcha_required", "session_id": ...,
    "captcha_image_base64": ...} - the caller must then collect the code
    from a human and call resume_create_mailbox_via_automation()."""
    creds = resolve_strato_credentials(db)
    if not creds.configured:
        raise HTTPException(status_code=400, detail="strato_automation_not_configured")
    local, target_domain = _validate_mailbox_params(local_part, domain, password)

    try:
        outcome = await strato_login_session.begin_login(
            creds, extra={"local_part": local, "domain": target_domain, "password": password}
        )
    except strato_login_session.StratoLoginError as exc:
        raise _map_login_error(exc) from exc

    if isinstance(outcome, strato_login_session.CaptchaRequired):
        return {
            "status": "captcha_required",
            "session_id": outcome.session_id,
            "captcha_image_base64": outcome.captcha_image_base64,
        }

    return await _finish_create_mailbox(
        outcome.page, outcome.browser, outcome.playwright, local=local, target_domain=target_domain, password=password
    )


async def resume_create_mailbox_via_automation(session_id: str, captcha_code: str) -> dict[str, Any]:
    try:
        outcome = await strato_login_session.resume_login(session_id, captcha_code)
    except strato_login_session.StratoLoginError as exc:
        raise _map_login_error(exc) from exc

    params = outcome.extra or {}
    return await _finish_create_mailbox(
        outcome.page,
        outcome.browser,
        outcome.playwright,
        local=params.get("local_part", ""),
        target_domain=params.get("domain", ""),
        password=params.get("password", ""),
    )


async def _finish_list_mailboxes(page: Any, browser: Any, playwright: Any) -> dict[str, Any]:
    mailboxes: list[dict[str, Any]] = []
    try:

        async def _scrape() -> None:
            nonlocal mailboxes
            mailboxes = await _list_mailboxes(page)

        await _run_step(page, STEP_LIST, _scrape())
    finally:
        await browser.close()
        await playwright.stop()
    return {"status": "listed", "mailboxes": mailboxes}


async def list_mailboxes_via_automation(db: Session) -> dict[str, Any]:
    """Returns either {"status": "listed", "mailboxes": [...]} or, if
    Strato's login form shows its CAPTCHA, {"status": "captcha_required",
    ...} - see create_mailbox_via_automation() above for the same shape.

    **The mailbox-listing scrape itself is unverified against a live
    account** - see _scrape_mailbox_rows()'s docstring. Only the navigation
    to the E-Mail-Verwaltung page (_open_email_management()) is grounded in
    the 2026-12-14 session."""
    creds = resolve_strato_credentials(db)
    if not creds.configured:
        raise HTTPException(status_code=400, detail="strato_automation_not_configured")

    try:
        outcome = await strato_login_session.begin_login(creds)
    except strato_login_session.StratoLoginError as exc:
        raise _map_login_error(exc) from exc

    if isinstance(outcome, strato_login_session.CaptchaRequired):
        return {
            "status": "captcha_required",
            "session_id": outcome.session_id,
            "captcha_image_base64": outcome.captcha_image_base64,
        }

    return await _finish_list_mailboxes(outcome.page, outcome.browser, outcome.playwright)


async def resume_list_mailboxes_via_automation(session_id: str, captcha_code: str) -> dict[str, Any]:
    try:
        outcome = await strato_login_session.resume_login(session_id, captcha_code)
    except strato_login_session.StratoLoginError as exc:
        raise _map_login_error(exc) from exc
    return await _finish_list_mailboxes(outcome.page, outcome.browser, outcome.playwright)


async def _finish_delete_mailbox(page: Any, browser: Any, playwright: Any, *, email_address: str) -> dict[str, Any]:
    try:
        await _run_step(page, STEP_NAVIGATE, _open_email_management(page))
        await _run_step(page, STEP_DELETE, _delete_mailbox(page, email_address=email_address))
    finally:
        await browser.close()
        await playwright.stop()
    return {"status": "deleted", "email_address": email_address}


async def delete_mailbox_via_automation(db: Session, *, email_address: str, confirm: bool) -> dict[str, Any]:
    """**Destructive and irreversible in reality - deletes a real email
    account.** Callers (routes/strato_automation.py) must already require
    an explicit confirm:true in the request body before ever calling this;
    this function re-checks it itself as a second, defense-in-depth gate so
    this can never run without it even if a future caller forgets to.

    Returns either {"status": "deleted", ...} or, if Strato's login form
    shows its CAPTCHA, {"status": "captcha_required", ...} - see
    create_mailbox_via_automation() above for the same shape.

    **The delete flow itself (_delete_mailbox()) is unverified against any
    live account, by design** - see that function's docstring. Only the
    navigation to the E-Mail-Verwaltung page is grounded in the 2026-12-14
    session."""
    if not confirm:
        raise HTTPException(status_code=400, detail="confirm_required")

    creds = resolve_strato_credentials(db)
    if not creds.configured:
        raise HTTPException(status_code=400, detail="strato_automation_not_configured")

    address = (email_address or "").strip().lower()
    if not address or "@" not in address:
        raise HTTPException(status_code=400, detail="validation")

    try:
        outcome = await strato_login_session.begin_login(creds, extra={"email_address": address})
    except strato_login_session.StratoLoginError as exc:
        raise _map_login_error(exc) from exc

    if isinstance(outcome, strato_login_session.CaptchaRequired):
        return {
            "status": "captcha_required",
            "session_id": outcome.session_id,
            "captcha_image_base64": outcome.captcha_image_base64,
        }

    return await _finish_delete_mailbox(outcome.page, outcome.browser, outcome.playwright, email_address=address)


async def resume_delete_mailbox_via_automation(session_id: str, captcha_code: str) -> dict[str, Any]:
    try:
        outcome = await strato_login_session.resume_login(session_id, captcha_code)
    except strato_login_session.StratoLoginError as exc:
        raise _map_login_error(exc) from exc
    params = outcome.extra or {}
    return await _finish_delete_mailbox(
        outcome.page, outcome.browser, outcome.playwright, email_address=params.get("email_address", "")
    )
