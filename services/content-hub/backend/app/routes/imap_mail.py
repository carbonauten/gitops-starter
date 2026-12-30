from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..ai_service import ai_configured, draft_email_reply, summarize_article, translate_email_body
from ..audit_service import log_audit
from ..database import get_db
from ..dependencies import require_imap_manager, require_it_master
from ..imap_access import user_can_use_mailbox
from ..imap_config_service import (
    create_imap_account,
    delete_imap_account,
    get_imap_account_row,
    get_imap_credentials,
    get_smtp_credentials,
    list_imap_accounts,
    update_imap_account,
)
from ..imap_mail_service import get_attachment, get_message, list_folders, list_messages, test_connection
from ..smtp_mail_service import send_mail
from ..user_integration_store import decrypt_secret

router = APIRouter(prefix="/api/imap-mail", tags=["imap-mail"])


class ImapAccountCreate(BaseModel):
    label: str = Field(..., min_length=1, max_length=200)
    host: str = Field(..., min_length=1, max_length=300)
    port: int = Field(default=993, ge=1, le=65535)
    use_ssl: bool = Field(default=True)
    username: str = Field(..., min_length=1, max_length=300)
    password: str = Field(..., min_length=1, max_length=300)
    folder: str = Field(default="INBOX", max_length=200)
    # All three optional - see imap_config_service.get_smtp_credentials for
    # the derived-default fallback used when these are left unset.
    smtp_host: str | None = Field(default=None, max_length=300)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_use_ssl: bool | None = Field(default=None)


class ImapAccountUpdate(BaseModel):
    label: str = Field(..., min_length=1, max_length=200)
    host: str = Field(..., min_length=1, max_length=300)
    port: int = Field(default=993, ge=1, le=65535)
    use_ssl: bool = Field(default=True)
    username: str = Field(..., min_length=1, max_length=300)
    # Blank keeps the stored password - same convention as the create form
    # being the only place a password is required.
    password: str = Field(default="", max_length=300)
    folder: str = Field(default="INBOX", max_length=200)
    smtp_host: str | None = Field(default=None, max_length=300)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_use_ssl: bool | None = Field(default=None)


class ImapSummarizeRequest(BaseModel):
    language: str = Field(default="de", max_length=10)
    folder: str = Field(default="", max_length=200)


class ImapDraftReplyRequest(BaseModel):
    instructions: str = Field(default="", max_length=2000)
    language: str = Field(default="de", max_length=10)
    folder: str = Field(default="", max_length=200)


class ImapTranslateRequest(BaseModel):
    target_language: str = Field(..., max_length=10)
    folder: str = Field(default="", max_length=200)


class ImapSendRequest(BaseModel):
    to: list[str] = Field(..., min_length=1, max_length=50)
    cc: list[str] = Field(default_factory=list, max_length=50)
    subject: str = Field(default="", max_length=500)
    body_text: str = Field(default="", max_length=100_000)
    body_html: str = Field(default="", max_length=200_000)


class ImapReplyRequest(BaseModel):
    body_text: str = Field(default="", max_length=100_000)
    body_html: str = Field(default="", max_length=200_000)
    cc: list[str] = Field(default_factory=list, max_length=50)
    # Overrides the reply recipient (defaults to the original message's
    # From address) - lets the UI's "reply all" / "reply to a different
    # address" case work without a second endpoint.
    to: list[str] | None = Field(default=None, max_length=50)
    # Overrides the auto "Re: <original subject>" (still de-duplicated by
    # the caller, not this route, when they edit it down to blank/unset) -
    # the compose UI pre-fills this but lets the user change it.
    subject: str | None = Field(default=None, max_length=500)
    folder: str = Field(default="", max_length=200)


def _require_mailbox_access(db: Session, user: dict, account_id: str):
    row = get_imap_account_row(db, account_id)
    if not user_can_use_mailbox(user, row.username):
        raise HTTPException(status_code=403, detail="forbidden")
    return row


@router.get("/accounts")
def get_accounts(
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    return {"accounts": list_imap_accounts(db, user)}


@router.post("/accounts", status_code=201)
def post_account(
    payload: ImapAccountCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_it_master),
) -> dict:
    # Fail fast with a clear, translated error (wrong host/port/password) instead
    # of only finding out once someone later opens the mailbox.
    test_connection(
        host=payload.host,
        port=payload.port,
        use_ssl=payload.use_ssl,
        username=payload.username,
        password=payload.password,
        folder=payload.folder,
    )
    account = create_imap_account(
        db,
        label=payload.label,
        host=payload.host,
        port=payload.port,
        use_ssl=payload.use_ssl,
        username=payload.username,
        password=payload.password,
        folder=payload.folder,
        actor=user,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        smtp_use_ssl=payload.smtp_use_ssl,
    )
    log_audit(db, entity_type="imap_mail_account", entity_id=account["id"], action="created", actor=user)
    return {"account": account}


@router.put("/accounts/{account_id}")
def put_account(
    account_id: str,
    payload: ImapAccountUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_it_master),
) -> dict:
    existing = get_imap_account_row(db, account_id)
    # Same fail-fast test as on create, using the new password if one was
    # given, otherwise the still-encrypted stored one (blank means "keep").
    effective_password = payload.password or decrypt_secret(existing.password_enc or "")
    test_connection(
        host=payload.host,
        port=payload.port,
        use_ssl=payload.use_ssl,
        username=payload.username,
        password=effective_password,
        folder=payload.folder,
    )
    account = update_imap_account(
        db,
        account_id,
        label=payload.label,
        host=payload.host,
        port=payload.port,
        use_ssl=payload.use_ssl,
        username=payload.username,
        password=payload.password,
        folder=payload.folder,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        smtp_use_ssl=payload.smtp_use_ssl,
    )
    log_audit(db, entity_type="imap_mail_account", entity_id=account_id, action="updated", actor=user)
    return {"account": account}


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account_route(
    account_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_it_master),
):
    delete_imap_account(db, account_id)
    log_audit(db, entity_type="imap_mail_account", entity_id=account_id, action="deleted", actor=user)
    return Response(status_code=204)


@router.post("/accounts/{account_id}/test")
def test_account_route(
    account_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    """Re-check a saved mailbox with its stored credentials. Lets the UI show
    a per-mailbox "connected / password wrong" status - the usual failure
    after someone changes the mailbox password in Strato webmail, which this
    platform has no way to notice on its own."""
    _require_mailbox_access(db, user, account_id)
    creds = get_imap_credentials(db, account_id)
    try:
        test_connection(
            host=creds.host,
            port=creds.port,
            use_ssl=creds.use_ssl,
            username=creds.username,
            password=creds.password,
            folder=creds.folder,
        )
    except HTTPException as exc:
        # A failed check is an expected answer here, not a request error:
        # return the reason code so the UI can tell "wrong password" (offer
        # to enter the new one) apart from "server unreachable".
        if exc.status_code == 502 and isinstance(exc.detail, str) and exc.detail.startswith("imap_"):
            return {"ok": False, "error": exc.detail}
        raise
    return {"ok": True, "error": None}


@router.get("/accounts/{account_id}/folders")
def get_folders_route(
    account_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    return {"folders": list_folders(creds=get_imap_credentials(db, account_id))}


@router.get("/accounts/{account_id}/messages")
def get_messages_route(
    account_id: str,
    top: int = 30,
    q: str = "",
    folder: str = "",
    search_body: bool = False,
    date_from: str = "",
    date_to: str = "",
    unread_only: bool = False,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    creds = get_imap_credentials(db, account_id)
    # "all" is a sentinel on the existing single `folder` string param
    # (rather than a second boolean param) - it already flows end-to-end as
    # a query string and through ImapFolder's own `name` values, so this
    # reuses that path instead of adding a parallel one.
    all_folders = folder.strip().lower() == "all"
    return {
        "messages": list_messages(
            creds=creds,
            limit=top,
            search=q,
            folder=None if all_folders else (folder or None),
            search_body=search_body,
            date_from=date_from or None,
            date_to=date_to or None,
            unread_only=unread_only,
            all_folders=all_folders,
        )
    }


@router.get("/accounts/{account_id}/messages/{message_id}")
def get_message_route(
    account_id: str,
    message_id: str,
    folder: str = "",
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    creds = get_imap_credentials(db, account_id)
    return {"message": get_message(creds=creds, message_id=message_id, folder=folder or None)}


@router.get("/accounts/{account_id}/messages/{message_id}/attachments/{attachment_index}")
def get_attachment_route(
    account_id: str,
    message_id: str,
    attachment_index: int,
    folder: str = "",
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> Response:
    _require_mailbox_access(db, user, account_id)
    creds = get_imap_credentials(db, account_id)
    content, filename, content_type = get_attachment(
        creds=creds,
        message_id=message_id,
        attachment_index=attachment_index,
        folder=folder or None,
    )
    safe_filename = filename.replace('"', "").replace("\r", "").replace("\n", "")
    return Response(
        content=content,
        media_type=content_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_filename}"'},
    )


@router.post("/accounts/{account_id}/messages/{message_id}/summarize")
def summarize_message_route(
    account_id: str,
    message_id: str,
    payload: ImapSummarizeRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    if not ai_configured():
        raise HTTPException(status_code=503, detail="ai_not_configured")
    message = get_message(
        creds=get_imap_credentials(db, account_id), message_id=message_id, folder=payload.folder or None
    )
    summary = summarize_article(
        title=str(message.get("subject") or ""),
        content=str(message.get("body") or ""),
        language=payload.language,
    )
    if not summary:
        raise HTTPException(status_code=502, detail="ai_summary_failed")
    return {"summary": summary}


@router.post("/accounts/{account_id}/messages/{message_id}/draft-reply")
def draft_reply_route(
    account_id: str,
    message_id: str,
    payload: ImapDraftReplyRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    if not ai_configured():
        raise HTTPException(status_code=503, detail="ai_not_configured")
    message = get_message(
        creds=get_imap_credentials(db, account_id), message_id=message_id, folder=payload.folder or None
    )
    reply = draft_email_reply(
        subject=str(message.get("subject") or ""),
        body=str(message.get("body") or ""),
        sender_name=str((message.get("from") or {}).get("name") or ""),
        instructions=payload.instructions,
        language=payload.language,
    )
    if not reply:
        raise HTTPException(status_code=502, detail="ai_draft_failed")
    return {"reply": reply}


@router.post("/accounts/{account_id}/messages/{message_id}/translate")
def translate_message_route(
    account_id: str,
    message_id: str,
    payload: ImapTranslateRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    if not ai_configured():
        raise HTTPException(status_code=503, detail="ai_not_configured")
    message = get_message(
        creds=get_imap_credentials(db, account_id), message_id=message_id, folder=payload.folder or None
    )
    translated = translate_email_body(
        body=str(message.get("body") or ""),
        body_type=str(message.get("body_type") or "text"),
        target_language=payload.target_language,
    )
    if not translated:
        raise HTTPException(status_code=502, detail="ai_translation_failed")
    return {"translation": {"body": translated, "body_type": message.get("body_type") or "text"}}


@router.post("/accounts/{account_id}/send", status_code=202)
def send_message_route(
    account_id: str,
    payload: ImapSendRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    """Compose-new send, unrelated to any existing message. See
    reply_message_route below for replying to one with correct threading
    headers - that's a separate endpoint rather than an optional
    source-message-id here, since the two have meaningfully different
    request shapes (subject/to are required here, derived there)."""
    _require_mailbox_access(db, user, account_id)
    send_mail(
        creds=get_smtp_credentials(db, account_id),
        to=payload.to,
        subject=payload.subject,
        body_text=payload.body_text or None,
        body_html=payload.body_html or None,
        cc=payload.cc,
    )
    log_audit(db, entity_type="imap_mail_account", entity_id=account_id, action="mail_sent", actor=user)
    return {"sent": True}


@router.post("/accounts/{account_id}/messages/{message_id}/reply", status_code=202)
def reply_message_route(
    account_id: str,
    message_id: str,
    payload: ImapReplyRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_imap_manager),
) -> dict:
    _require_mailbox_access(db, user, account_id)
    creds = get_imap_credentials(db, account_id)
    original = get_message(creds=creds, message_id=message_id, folder=payload.folder or None)

    if payload.subject and payload.subject.strip():
        subject = payload.subject.strip()
    else:
        original_subject = str(original.get("subject") or "")
        subject = (
            original_subject
            if re.match(r"^\s*re\s*:", original_subject, re.IGNORECASE)
            else f"Re: {original_subject}"
        )

    to = payload.to if payload.to else [str((original.get("from") or {}).get("email") or "")]
    to = [addr for addr in to if addr]
    if not to:
        raise HTTPException(status_code=400, detail="validation")

    # RFC 5322 threading: In-Reply-To is the immediate parent's Message-ID;
    # References is the parent's own References chain with that Message-ID
    # appended (or just the Message-ID, for a first reply with no existing
    # chain) - this is what makes mail clients group the reply with the
    # original thread instead of showing it as unrelated.
    original_message_id = original.get("message_id")
    references = None
    if original_message_id:
        existing_references = str(original.get("references") or "").strip()
        references = f"{existing_references} {original_message_id}".strip() if existing_references else original_message_id

    send_mail(
        creds=get_smtp_credentials(db, account_id),
        to=to,
        subject=subject,
        body_text=payload.body_text or None,
        body_html=payload.body_html or None,
        cc=payload.cc,
        in_reply_to=original_message_id,
        references=references,
    )
    log_audit(db, entity_type="imap_mail_account", entity_id=account_id, action="mail_replied", actor=user)
    return {"sent": True}
