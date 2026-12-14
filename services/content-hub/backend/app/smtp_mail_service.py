"""Outbound mail for the generic IMAP mailbox viewer (imap_mail_service.py /
routes/imap_mail.py) - compose-new and reply sending, using the same
basic-auth credentials already stored for IMAP (see imap_config_service.py's
get_smtp_credentials). Modeled on mailbox_org_service.py's
_send_invite_email(): stdlib smtplib + email.message.EmailMessage, same
try/except around smtplib.SMTPException/OSError. Unlike that function this
one is reached directly from an API route (not a best-effort background
notification), so failures are raised as HTTPExceptions instead of being
swallowed into a bool return.
"""

from __future__ import annotations

import logging
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from fastapi import HTTPException

from .imap_config_service import SmtpCredentials

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_recipients(to: list[str], cc: list[str] | None) -> tuple[list[str], list[str]]:
    to = [addr.strip() for addr in (to or []) if addr and addr.strip()]
    cc = [addr.strip() for addr in (cc or []) if addr and addr.strip()]
    if not to:
        raise HTTPException(status_code=400, detail="validation")
    for addr in [*to, *cc]:
        if not _EMAIL_RE.match(addr):
            raise HTTPException(status_code=400, detail="validation")
    return to, cc


def _connect(creds: SmtpCredentials) -> smtplib.SMTP:
    try:
        client: smtplib.SMTP = (
            smtplib.SMTP_SSL(creds.host, creds.port, timeout=15)
            if creds.use_ssl
            else smtplib.SMTP(creds.host, creds.port, timeout=15)
        )
        if not creds.use_ssl:
            client.starttls()
        client.login(creds.username, creds.password)
    except (smtplib.SMTPException, OSError) as exc:
        # Never log creds.password - only the host/port/username, same as
        # imap_mail_service._connect's equivalent warning.
        logger.warning("SMTP connect/login failed for %s:%s (%s): %s", creds.host, creds.port, creds.username, exc)
        raise HTTPException(status_code=502, detail="imap_smtp_send_failed") from exc
    return client


def send_mail(
    *,
    creds: SmtpCredentials,
    to: list[str],
    subject: str,
    body_text: str | None = None,
    body_html: str | None = None,
    cc: list[str] | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> None:
    """Sends one email via the account's SMTP credentials. At least one of
    body_text/body_html must be given; when both are given the message is a
    multipart/alternative (plain fallback + HTML), same convention browsers
    and mail clients use. in_reply_to/references, when given, are written
    verbatim as the RFC 5322 In-Reply-To/References headers - the caller
    (routes/imap_mail.py's reply endpoint) is responsible for deriving them
    from the original message's own Message-ID/References."""
    to_list, cc_list = _validate_recipients(to, cc)
    if not (body_text or "").strip() and not (body_html or "").strip():
        raise HTTPException(status_code=400, detail="validation")

    message = EmailMessage()
    message["Subject"] = subject or "(kein Betreff)"
    message["From"] = formataddr((creds.from_name, creds.username))
    message["To"] = ", ".join(to_list)
    if cc_list:
        message["Cc"] = ", ".join(cc_list)
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
    if references:
        message["References"] = references

    if body_text:
        message.set_content(body_text)
    else:
        # No plain-text alternative was supplied - fall back to the raw HTML
        # as the "plain" part too, same as having no alternative at all,
        # rather than sending an empty body.
        message.set_content(body_html)
    if body_html:
        message.add_alternative(body_html, subtype="html")

    client = _connect(creds)
    try:
        all_recipients = [*to_list, *cc_list]
        client.send_message(message, to_addrs=all_recipients)
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning("SMTP send failed for %s via %s: %s", creds.username, creds.host, exc)
        raise HTTPException(status_code=502, detail="imap_smtp_send_failed") from exc
    finally:
        try:
            client.quit()
        except Exception:  # noqa: BLE001 - best-effort cleanup, connection may already be unusable
            pass
