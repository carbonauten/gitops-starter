"""Generic IMAP mailbox integration (e.g. for Strato-hosted mailboxes).

Unlike the Outlook integration (OAuth2 against Microsoft Graph), this talks
directly to any standard IMAP server using basic auth - host/port/username/
password configured per-account by an IT-Master (see imap_config_service.py).
Providers like Strato publish no REST API for mailbox access, only IMAP/SMTP,
so this is the only way to surface those mailboxes inside the platform.

Note: written against Python's stdlib imaplib/email per the IMAP4rev1 spec,
but has not been exercised against a live Strato (or any other) mailbox -
verify against your real account before relying on it in production.
"""

from __future__ import annotations

import base64
import email
import email.policy
import imaplib
import logging
import re
from datetime import datetime, timezone
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from typing import Any

from fastapi import HTTPException

from .imap_config_service import ImapCredentials

logger = logging.getLogger(__name__)

# How much of the raw message to pull for the list view's preview snippet -
# enough for headers (which come first) plus a bit of body, without
# downloading the whole message for every row. BODYSTRUCTURE (see
# _has_attachments) is intentionally NOT truncation-limited - it's returned
# inline by the server regardless of this byte range, so attachment
# detection stays reliable even though the preview text itself may cut off
# mid-body for long messages.
PREVIEW_FETCH_BYTES = 4000
_TAG_PATTERN = re.compile(r"<[^>]+>")


def _connect(creds: ImapCredentials) -> imaplib.IMAP4:
    try:
        conn: imaplib.IMAP4 = (
            imaplib.IMAP4_SSL(creds.host, creds.port) if creds.use_ssl else imaplib.IMAP4(creds.host, creds.port)
        )
    except OSError as exc:
        logger.warning("IMAP connect failed for %s:%s: %s", creds.host, creds.port, exc)
        raise HTTPException(status_code=502, detail="imap_connect_failed") from exc

    try:
        conn.login(creds.username, creds.password)
    except imaplib.IMAP4.error as exc:
        logger.warning("IMAP login failed for %s on %s: %s", creds.username, creds.host, exc)
        try:
            conn.logout()
        except Exception:  # noqa: BLE001 - best-effort cleanup after a failed login
            pass
        raise HTTPException(status_code=502, detail="imap_login_failed") from exc
    return conn


def _disconnect(conn: imaplib.IMAP4) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001 - best-effort cleanup, connection may already be unusable
        pass
    try:
        conn.logout()
    except Exception:  # noqa: BLE001
        pass


def _select_folder(conn: imaplib.IMAP4, folder: str) -> None:
    status, _ = conn.select(folder, readonly=True)
    if status != "OK":
        raise HTTPException(status_code=502, detail="imap_folder_not_found")


def _header_value(raw: Any) -> str:
    if raw is None:
        return ""
    return str(raw).strip()


def _parse_person(raw: str) -> dict[str, str]:
    name, addr = parseaddr(raw or "")
    return {"name": (name or "").strip(), "email": (addr or "").strip()}


def _parse_people(values: list[str] | None) -> list[dict[str, str]]:
    return [{"name": (name or "").strip(), "email": (addr or "").strip()} for name, addr in getaddresses(values or [])]


def _parse_date(raw: str) -> str | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _extract_preview(msg: Any, max_chars: int = 160) -> str:
    """Best-effort plain-text snippet for the list view. msg may be parsed
    from a truncated byte range (see PREVIEW_FETCH_BYTES above), so a
    multipart boundary can be cut off mid-way - the email package's default
    policy tolerates that (collects it as a "defect" rather than raising),
    but this is still wrapped defensively since that's never been verified
    against a real truncated multipart message."""
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is None:
            return ""
        content = part.get_content()
    except Exception:  # noqa: BLE001 - preview is a nice-to-have, never worth failing the request over
        return ""
    text = _TAG_PATTERN.sub(" ", content)
    text = " ".join(text.split())
    return text[:max_chars]


def _has_attachments(meta_raw: bytes | None) -> bool:
    """BODYSTRUCTURE is returned inline in the FETCH response line (not as a
    literal), so this is just a substring check on the same bytes
    imaplib.ParseFlags already scans for flags - no extra parsing needed.
    Heuristic: virtually all IMAP servers include the literal word
    "ATTACHMENT" as the Content-Disposition for attached parts."""
    return bool(meta_raw) and b"ATTACHMENT" in meta_raw.upper()


def test_connection(*, host: str, port: int, use_ssl: bool, username: str, password: str, folder: str) -> None:
    """Try an actual IMAP login + folder select without touching any stored
    account - used to fail fast with a clear error when saving new
    credentials, instead of only discovering a typo'd host/password the
    first time someone opens the mailbox."""
    creds = ImapCredentials(
        id="",
        label="",
        host=host,
        port=port,
        use_ssl=use_ssl,
        username=username,
        password=password,
        folder=folder or "INBOX",
    )
    conn = _connect(creds)
    try:
        _select_folder(conn, creds.folder)
    finally:
        _disconnect(conn)


_LIST_RESPONSE_PATTERN = re.compile(rb'^\((?P<flags>[^)]*)\)\s+"(?P<delim>[^"]*)"\s+(?P<name>.+)$')


def _decode_imap_utf7(name: str) -> str:
    """RFC 3501 "modified UTF-7" folder-name decoding (comma instead of slash
    in the base64 alphabet, no padding). Only matters for folder names with
    non-ASCII characters - plain names like INBOX/Sent/Trash pass through
    the fast path below untouched. Never verified against a real server;
    falls back to the raw name on any decoding error."""
    if "&" not in name:
        return name
    try:
        result: list[str] = []
        i = 0
        while i < len(name):
            char = name[i]
            if char == "&":
                end = name.find("-", i + 1)
                if end == -1:
                    result.append(name[i:])
                    break
                segment = name[i + 1 : end]
                if segment == "":
                    result.append("&")
                else:
                    b64 = segment.replace(",", "/")
                    padded = b64 + "=" * (-len(b64) % 4)
                    result.append(base64.b64decode(padded).decode("utf-16-be"))
                i = end + 1
            else:
                result.append(char)
                i += 1
        return "".join(result)
    except Exception:  # noqa: BLE001 - a folder name is never worth failing the request over
        return name


def _parse_list_response(raw: bytes) -> dict[str, Any] | None:
    match = _LIST_RESPONSE_PATTERN.match(raw)
    if not match:
        return None
    flags_raw = match.group("flags").upper()
    name_raw = match.group("name").strip()
    if name_raw.startswith(b'"') and name_raw.endswith(b'"'):
        name_raw = name_raw[1:-1]
    name = _decode_imap_utf7(name_raw.decode("utf-8", errors="replace"))
    return {
        "name": name,
        "selectable": b"\\NOSELECT" not in flags_raw,
    }


def list_folders(*, creds: ImapCredentials) -> list[dict[str, Any]]:
    conn = _connect(creds)
    try:
        status, data = conn.list()
        if status != "OK":
            raise HTTPException(status_code=502, detail="imap_search_failed")
        folders: list[dict[str, Any]] = []
        for raw in data or []:
            if not raw:
                continue
            parsed = _parse_list_response(raw if isinstance(raw, bytes) else bytes(raw))
            if parsed:
                folders.append(parsed)
        return folders
    finally:
        _disconnect(conn)


_MAX_LIMIT = 200  # bumped from the original 100: cross-folder search and the
# new date/unread filters make it easy to legitimately want more than 100
# results merged across folders; still bounded, not unlimited, same as before.


def _imap_date(value: str | None) -> str | None:
    """Converts a 'YYYY-MM-DD' date (as sent by the frontend date picker)
    into IMAP's own date format ('01-Jan-2024', per RFC 3501) for use with
    SINCE/BEFORE. Returns None for anything blank or unparseable, so a bad
    value is silently dropped from the search rather than breaking it."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%d-%b-%Y")
    except ValueError:
        return None


def _search_criteria(
    search: str,
    *,
    search_body: bool = False,
    date_from: str | None = None,
    date_to: str | None = None,
    unread_only: bool = False,
) -> tuple[str, ...]:
    """Multiple top-level IMAP SEARCH keys are implicitly AND-ed together
    (RFC 3501), so each filter below just appends its own key(s) - no need
    to build a nested boolean expression. search_body swaps the previous
    SUBJECT/FROM-only match for IMAP TEXT, which matches header *and* body
    content (the "free-text body search" gap this replaces)."""
    criteria: list[str] = []
    query = (search or "").strip().replace('"', "").replace("\\", "")
    if query:
        if search_body:
            criteria += ["TEXT", f'"{query}"']
        else:
            criteria += ["OR", "SUBJECT", f'"{query}"', "FROM", f'"{query}"']
    if unread_only:
        criteria.append("UNSEEN")
    since = _imap_date(date_from)
    if since:
        criteria += ["SINCE", since]
    before = _imap_date(date_to)
    if before:
        criteria += ["BEFORE", before]
    if not criteria:
        return ("ALL",)
    return tuple(criteria)


def _selectable_folder_names(conn: imaplib.IMAP4, *, fallback: str) -> list[str]:
    status, data = conn.list()
    if status != "OK":
        return [fallback]
    names: list[str] = []
    for raw in data or []:
        if not raw:
            continue
        parsed = _parse_list_response(raw if isinstance(raw, bytes) else bytes(raw))
        if parsed and parsed["selectable"]:
            names.append(parsed["name"])
    return names or [fallback]


def list_messages(
    *,
    creds: ImapCredentials,
    limit: int = 30,
    search: str = "",
    folder: str | None = None,
    search_body: bool = False,
    date_from: str | None = None,
    date_to: str | None = None,
    unread_only: bool = False,
    all_folders: bool = False,
) -> list[dict[str, Any]]:
    conn = _connect(creds)
    try:
        criteria = _search_criteria(
            search, search_body=search_body, date_from=date_from, date_to=date_to, unread_only=unread_only
        )
        capped_limit = max(1, min(limit, _MAX_LIMIT))
        # all_folders="search every selectable folder, merge, re-sort by date" -
        # a deliberate trade-off of more IMAP round-trips for a feature that's
        # only ever triggered by an explicit user action (an IT-Master or
        # mailbox user searching), never on every page load.
        folder_names = (
            _selectable_folder_names(conn, fallback=folder or creds.folder) if all_folders else [folder or creds.folder]
        )

        messages: list[dict[str, Any]] = []
        for folder_name in folder_names:
            _select_folder(conn, folder_name)
            status, data = conn.uid("search", None, *criteria)
            if status != "OK":
                raise HTTPException(status_code=502, detail="imap_search_failed")
            uids = data[0].split() if data and data[0] else []
            uids = uids[-capped_limit:]
            uids.reverse()  # most recent first

            for uid in uids:
                status, msg_data = conn.uid(
                    "fetch", uid, f"(FLAGS BODYSTRUCTURE BODY.PEEK[]<0.{PREVIEW_FETCH_BYTES}>)"
                )
                if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                meta_raw, raw_prefix = msg_data[0]
                flags = imaplib.ParseFlags(meta_raw) if meta_raw else ()
                msg = email.message_from_bytes(raw_prefix, policy=email.policy.default)
                uid_str = uid.decode() if isinstance(uid, bytes) else str(uid)
                messages.append(
                    {
                        "id": uid_str,
                        "folder": folder_name,
                        "subject": _header_value(msg.get("subject")) or "(ohne Betreff)",
                        "from": _parse_person(_header_value(msg.get("from"))),
                        "received_at": _parse_date(_header_value(msg.get("date"))),
                        "preview": _extract_preview(msg),
                        "is_read": b"\\Seen" in flags,
                        "has_attachments": _has_attachments(meta_raw),
                    }
                )

        if all_folders:
            messages.sort(key=lambda item: item.get("received_at") or "", reverse=True)
            messages = messages[:capped_limit]
        return messages
    finally:
        _disconnect(conn)


def _list_attachments(msg: Any) -> list[dict[str, Any]]:
    """Built on email.message.EmailMessage.iter_attachments() rather than a
    hand-rolled BODYSTRUCTURE parser - the stdlib already knows how to find
    attachment parts and decode their transfer encoding (base64/quoted-
    printable), which would otherwise have to be reimplemented. The index
    into this list (not a MIME part number) is what identifies an
    attachment for download, since it's re-derived the same way every time
    from the same deterministic message parse."""
    attachments: list[dict[str, Any]] = []
    try:
        parts = list(msg.iter_attachments())
    except Exception:  # noqa: BLE001 - a malformed MIME tree shouldn't break the whole message view
        return attachments
    for index, part in enumerate(parts):
        try:
            content = part.get_content()
            size = len(content) if isinstance(content, (bytes, str)) else 0
        except Exception:  # noqa: BLE001
            size = 0
        attachments.append(
            {
                "index": index,
                "filename": part.get_filename() or f"attachment-{index + 1}",
                "content_type": part.get_content_type(),
                "size": size,
            }
        )
    return attachments


def get_message(*, creds: ImapCredentials, message_id: str, folder: str | None = None) -> dict[str, Any]:
    conn = _connect(creds)
    try:
        _select_folder(conn, folder or creds.folder)
        uid = message_id.encode()
        status, msg_data = conn.uid("fetch", uid, "(FLAGS BODY.PEEK[])")
        if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
            raise HTTPException(status_code=404, detail="not_found")
        meta_raw, raw = msg_data[0]
        flags = imaplib.ParseFlags(meta_raw) if meta_raw else ()
        msg = email.message_from_bytes(raw, policy=email.policy.default)

        body = ""
        body_type = "text"
        html_part = msg.get_body(preferencelist=("html",))
        if html_part is not None:
            body = html_part.get_content()
            body_type = "html"
        else:
            plain_part = msg.get_body(preferencelist=("plain",))
            if plain_part is not None:
                body = plain_part.get_content()

        attachments = _list_attachments(msg)

        return {
            "id": message_id,
            "subject": _header_value(msg.get("subject")) or "(ohne Betreff)",
            "from": _parse_person(_header_value(msg.get("from"))),
            "to": _parse_people(msg.get_all("to")),
            "cc": _parse_people(msg.get_all("cc")),
            "received_at": _parse_date(_header_value(msg.get("date"))),
            "preview": _extract_preview(msg),
            "is_read": b"\\Seen" in flags,
            "has_attachments": bool(attachments),
            "attachments": attachments,
            "body": body,
            "body_type": body_type,
            # Raw Message-ID/References headers (RFC 5322) of *this* message -
            # not used anywhere in the read-only viewer, only by the reply
            # endpoint (routes/imap_mail.py) to build the correct
            # In-Reply-To/References headers on the outgoing reply.
            "message_id": _header_value(msg.get("message-id")) or None,
            "references": _header_value(msg.get("references")) or None,
        }
    finally:
        _disconnect(conn)


def get_attachment(
    *, creds: ImapCredentials, message_id: str, attachment_index: int, folder: str | None = None
) -> tuple[bytes, str, str]:
    """Re-fetches the full message and re-derives the same attachment list
    as get_message() - iter_attachments() order is deterministic for a
    given parse, so the index from a prior get_message() call still points
    at the right part."""
    conn = _connect(creds)
    try:
        _select_folder(conn, folder or creds.folder)
        uid = message_id.encode()
        status, msg_data = conn.uid("fetch", uid, "(BODY.PEEK[])")
        if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
            raise HTTPException(status_code=404, detail="not_found")
        _, raw = msg_data[0]
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        parts = list(msg.iter_attachments())
        if attachment_index < 0 or attachment_index >= len(parts):
            raise HTTPException(status_code=404, detail="not_found")
        part = parts[attachment_index]
        content = part.get_content()
        if isinstance(content, str):
            content = content.encode("utf-8")
        filename = part.get_filename() or f"attachment-{attachment_index + 1}"
        return content, filename, part.get_content_type()
    finally:
        _disconnect(conn)
