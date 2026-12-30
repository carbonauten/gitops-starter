from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import ImapMailAccount
from .imap_access import mailbox_kind, user_can_use_mailbox
from .user_integration_store import decrypt_secret, encrypt_secret


@dataclass(frozen=True)
class ImapCredentials:
    id: str
    label: str
    host: str
    port: int
    use_ssl: bool
    username: str
    password: str
    folder: str


@dataclass(frozen=True)
class SmtpCredentials:
    host: str
    port: int
    use_ssl: bool
    username: str
    password: str
    from_name: str


def _derive_smtp_host(imap_host: str) -> str | None:
    """Best-effort guess at the matching SMTP host for a given IMAP host -
    only ever used when the account has no explicit smtp_host set. Strato
    (imap.strato.de -> smtp.strato.de) is the confirmed real-world case this
    is written for, but the same "imap." -> "smtp." swap holds for most
    providers that follow that convention. Deliberately returns None (never
    a hardcoded fallback) when the host doesn't start with "imap." - better
    to ask the IT-Master to set smtp_host explicitly than to silently guess
    wrong for a provider that doesn't follow the convention."""
    host = (imap_host or "").strip().lower()
    if host.startswith("imap."):
        return "smtp." + host[len("imap."):]
    return None


def _account_summary(row: ImapMailAccount, user: dict[str, Any] | None = None) -> dict[str, Any]:
    summary = {
        "id": row.id,
        "label": row.label,
        "host": row.host,
        "port": row.port,
        "use_ssl": row.use_ssl,
        "username": row.username,
        "folder": row.folder,
        "smtp_host": row.smtp_host,
        "smtp_port": row.smtp_port,
        "smtp_use_ssl": row.smtp_use_ssl,
        "created_by_name": row.created_by_name,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if user is not None:
        summary["kind"] = mailbox_kind(str(user.get("email") or ""), row.username)
    return summary


def list_imap_accounts(
    db: Session,
    user: dict[str, Any] | None = None,
    *,
    include_all: bool = False,
) -> list[dict[str, Any]]:
    rows = db.scalars(select(ImapMailAccount).order_by(ImapMailAccount.label)).all()
    visible = []
    for row in rows:
        if user is not None and not include_all and not user_can_use_mailbox(user, row.username):
            continue
        visible.append(_account_summary(row, user))
    return visible


def get_imap_account_row(db: Session, account_id: str) -> ImapMailAccount:
    row = db.get(ImapMailAccount, account_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    return row


def get_imap_credentials(db: Session, account_id: str) -> ImapCredentials:
    row = get_imap_account_row(db, account_id)
    return ImapCredentials(
        id=row.id,
        label=row.label,
        host=row.host,
        port=row.port,
        use_ssl=row.use_ssl,
        username=row.username,
        password=decrypt_secret(row.password_enc or ""),
        folder=row.folder or "INBOX",
    )


def get_smtp_credentials(db: Session, account_id: str) -> SmtpCredentials:
    """Same stored username/password as IMAP (see get_imap_credentials) -
    Strato and comparable providers use one basic-auth login for both
    protocols. host/port/use_ssl come from the account's explicit smtp_*
    override when set; otherwise derived from the IMAP host/SSL choice
    (see _derive_smtp_host). Raises 400 rather than guessing wrong when
    there is no explicit host and none can be derived."""
    row = get_imap_account_row(db, account_id)

    host = (row.smtp_host or "").strip() or _derive_smtp_host(row.host)
    if not host:
        raise HTTPException(status_code=400, detail="imap_smtp_not_configured")

    if row.smtp_use_ssl is not None:
        use_ssl = row.smtp_use_ssl
    else:
        # Mirror the IMAP SSL choice: IMAPS (993) accounts guess SMTPS (465,
        # implicit TLS); plain-IMAP (143) accounts guess STARTTLS (587).
        use_ssl = bool(row.use_ssl)

    if row.smtp_port:
        port = row.smtp_port
    else:
        port = 465 if use_ssl else 587

    return SmtpCredentials(
        host=host,
        port=port,
        use_ssl=use_ssl,
        username=row.username,
        password=decrypt_secret(row.password_enc or ""),
        from_name=row.label or row.username,
    )


def create_imap_account(
    db: Session,
    *,
    label: str,
    host: str,
    port: int,
    use_ssl: bool,
    username: str,
    password: str,
    folder: str,
    actor: dict[str, Any],
    smtp_host: str | None = None,
    smtp_port: int | None = None,
    smtp_use_ssl: bool | None = None,
) -> dict[str, Any]:
    label = (label or "").strip()
    host = (host or "").strip()
    username = (username or "").strip()
    password = password or ""
    if not label or not host or not username or not password:
        raise HTTPException(status_code=400, detail="validation")

    row = ImapMailAccount(
        id=str(uuid4()),
        label=label,
        host=host,
        port=port or (993 if use_ssl else 143),
        use_ssl=use_ssl,
        username=username,
        password_enc=encrypt_secret(password),
        folder=(folder or "INBOX").strip() or "INBOX",
        smtp_host=(smtp_host or "").strip() or None,
        smtp_port=smtp_port or None,
        smtp_use_ssl=smtp_use_ssl,
        created_by_id=str(actor.get("id") or actor.get("db_id") or ""),
        created_by_name=str(actor.get("name") or ""),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _account_summary(row)


def update_imap_account(
    db: Session,
    account_id: str,
    *,
    label: str,
    host: str,
    port: int,
    use_ssl: bool,
    username: str,
    password: str,
    folder: str,
    smtp_host: str | None = None,
    smtp_port: int | None = None,
    smtp_use_ssl: bool | None = None,
) -> dict[str, Any]:
    row = get_imap_account_row(db, account_id)
    label = (label or "").strip()
    host = (host or "").strip()
    username = (username or "").strip()
    if not label or not host or not username:
        raise HTTPException(status_code=400, detail="validation")

    row.label = label
    row.host = host
    row.port = port or (993 if use_ssl else 143)
    row.use_ssl = use_ssl
    row.username = username
    row.folder = (folder or "INBOX").strip() or "INBOX"
    row.smtp_host = (smtp_host or "").strip() or None
    row.smtp_port = smtp_port or None
    row.smtp_use_ssl = smtp_use_ssl
    # Blank password on edit means "keep the stored one" - matches the
    # Mailcow/Entra config forms' existing convention.
    if password:
        row.password_enc = encrypt_secret(password)
    db.commit()
    db.refresh(row)
    return _account_summary(row)


def delete_imap_account(db: Session, account_id: str) -> None:
    row = get_imap_account_row(db, account_id)
    db.delete(row)
    db.commit()
