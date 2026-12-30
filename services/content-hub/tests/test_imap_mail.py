from __future__ import annotations

from email.message import EmailMessage
from unittest.mock import patch


def _build_raw_message() -> bytes:
    msg = EmailMessage()
    msg["Subject"] = "Hallo Welt"
    msg["From"] = "Sender <sender@test.de>"
    msg["To"] = "empfaenger@test.de"
    msg["Date"] = "Mon, 01 Jan 2024 10:00:00 +0000"
    msg.set_content("Hallo, das ist der Text.")
    return msg.as_bytes()


def _build_raw_message_dated(subject: str, date_str: str, *, message_id: str = "", references: str = "") -> bytes:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = "Sender <sender@test.de>"
    msg["To"] = "empfaenger@test.de"
    msg["Date"] = date_str
    if message_id:
        msg["Message-ID"] = message_id
    if references:
        msg["References"] = references
    msg.set_content("Text.")
    return msg.as_bytes()


def _build_raw_message_with_attachment() -> bytes:
    msg = EmailMessage()
    msg["Subject"] = "Mit Anhang"
    msg["From"] = "Sender <sender@test.de>"
    msg["To"] = "empfaenger@test.de"
    msg["Date"] = "Mon, 01 Jan 2024 10:00:00 +0000"
    msg.set_content("Siehe Anhang.")
    msg.add_attachment(b"%PDF-1.4 fake pdf bytes", maintype="application", subtype="pdf", filename="invoice.pdf")
    return msg.as_bytes()


class FakeImapConnection:
    """Standalone fake, not a real imaplib.IMAP4 - patching imaplib.IMAP4_SSL
    directly would require a real TCP handshake. We patch the module's own
    _connect() helper instead, same approach as the Mailcow httpx fake.

    Both the list and detail fetches now request BODY.PEEK[] (optionally
    byte-ranged) plus BODYSTRUCTURE, so a single full_raw response serves
    both - include_bodystructure lets a test simulate a message with an
    attachment, since real servers put the word ATTACHMENT inline in the
    same response line imaplib.ParseFlags already scans for flags. Actual
    attachment detection/download (get_message/get_attachment) now goes
    through email.message.EmailMessage.iter_attachments() on the real
    parsed message instead, so full_raw itself needs a genuine multipart
    message for those tests - see _build_raw_message_with_attachment()."""

    def __init__(self, uids: list[bytes], full_raw: bytes, has_attachment: bool = False):
        self.uids = uids
        self.full_raw = full_raw
        self.has_attachment = has_attachment
        self.search_calls: list[tuple] = []
        self.select_calls: list[str] = []

    def select(self, folder, readonly=True):
        self.select_calls.append(folder)
        return "OK", [b"1"]

    def list(self, directory='""', pattern="*"):
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren) "/" "Sent"',
            b'(\\Noselect \\HasChildren) "/" "[Gmail]"',
        ]

    def uid(self, command, *args):
        if command == "search":
            self.search_calls.append(args)
            return "OK", [b" ".join(self.uids)]
        if command == "fetch":
            uid = args[0]
            bodystructure = (
                '(("APPLICATION" "PDF" ("NAME" "invoice.pdf") NIL NIL "BASE64" 4096 NIL '
                '("ATTACHMENT" ("FILENAME" "invoice.pdf")) NIL))'
                if self.has_attachment
                else '("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "7BIT" 123 5)'
            )
            meta = (
                f"{uid.decode()} (FLAGS (\\Seen) BODYSTRUCTURE {bodystructure} "
                f"BODY[] {{{len(self.full_raw)}}}"
            ).encode()
            return "OK", [(meta, self.full_raw), b")"]
        raise AssertionError(f"unexpected uid command: {command}")

    def close(self):
        pass

    def logout(self):
        pass


class FakeMultiFolderImapConnection:
    """Like FakeImapConnection, but returns a different (uids, raw message)
    pair depending on whichever folder was most recently select()-ed - used
    to exercise all_folders=True search, which selects multiple folders in
    turn within a single connection."""

    def __init__(self, folder_messages: dict[str, tuple[list[bytes], bytes]]):
        self.folder_messages = folder_messages
        self.current_folder: str | None = None
        self.select_calls: list[str] = []

    def select(self, folder, readonly=True):
        self.current_folder = folder
        self.select_calls.append(folder)
        return "OK", [b"1"]

    def list(self, directory='""', pattern="*"):
        return "OK", [f'(\\HasNoChildren) "/" "{name}"'.encode() for name in self.folder_messages]

    def uid(self, command, *args):
        uids, full_raw = self.folder_messages.get(self.current_folder, ([], b""))
        if command == "search":
            return "OK", [b" ".join(uids)]
        if command == "fetch":
            uid = args[0]
            meta = (
                f'{uid.decode()} (FLAGS (\\Seen) BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "7BIT" '
                f"123 5) BODY[] {{{len(full_raw)}}}"
            ).encode()
            return "OK", [(meta, full_raw), b")"]
        raise AssertionError(f"unexpected uid command: {command}")

    def close(self):
        pass

    def logout(self):
        pass


def _create_account(it_auth_client) -> dict:
    # Creating an account now tests the connection before saving, so even a
    # "just create it" call needs a working fake IMAP connection patched in.
    with patch("app.imap_mail_service._connect", return_value=FakeImapConnection(uids=[], full_raw=b"")):
        response = it_auth_client.post(
            "/api/imap-mail/accounts",
            json={
                "label": "Info (Strato)",
                "host": "imap.strato.de",
                "port": 993,
                "use_ssl": True,
                "username": "info@carbonauten.com",
                "password": "super-secret",
                "folder": "INBOX",
            },
        )
    assert response.status_code == 201
    return response.json()["account"]


def test_editor_can_list_imap_accounts_without_admin_flag(auth_client):
    response = auth_client.get("/api/imap-mail/accounts")
    assert response.status_code == 200
    assert response.json()["accounts"] == []


def test_it_master_creates_lists_and_deletes_account(it_auth_client):
    account = _create_account(it_auth_client)
    assert account["label"] == "Info (Strato)"
    assert account["host"] == "imap.strato.de"
    assert "password" not in account

    listing = it_auth_client.get("/api/imap-mail/accounts")
    assert listing.status_code == 200
    assert any(entry["id"] == account["id"] for entry in listing.json()["accounts"])

    deleted = it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")
    assert deleted.status_code == 204

    listing_after = it_auth_client.get("/api/imap-mail/accounts")
    assert not any(entry["id"] == account["id"] for entry in listing_after.json()["accounts"])


def test_create_account_rejects_missing_password(it_auth_client):
    response = it_auth_client.post(
        "/api/imap-mail/accounts",
        json={
            "label": "Broken",
            "host": "imap.strato.de",
            "username": "broken@carbonauten.com",
            "password": "",
        },
    )
    assert response.status_code in (400, 422)


def test_list_and_get_messages_via_fake_imap(it_auth_client):
    account = _create_account(it_auth_client)
    full_raw = _build_raw_message()
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=full_raw)

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        listing = it_auth_client.get(f"/api/imap-mail/accounts/{account['id']}/messages")
        assert listing.status_code == 200
        messages = listing.json()["messages"]
        assert len(messages) == 1
        assert messages[0]["subject"] == "Hallo Welt"
        assert messages[0]["from"]["email"] == "sender@test.de"
        assert messages[0]["is_read"] is True
        assert messages[0]["preview"] == "Hallo, das ist der Text."
        assert messages[0]["has_attachments"] is False

        detail = it_auth_client.get(f"/api/imap-mail/accounts/{account['id']}/messages/1")
        assert detail.status_code == 200
        message = detail.json()["message"]
        assert message["subject"] == "Hallo Welt"
        assert message["body_type"] == "text"
        assert "Hallo, das ist der Text." in message["body"]
        assert message["preview"] == "Hallo, das ist der Text."
        assert message["has_attachments"] is False

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_list_messages_detects_attachment_from_bodystructure(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message(), has_attachment=True)

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        listing = it_auth_client.get(f"/api/imap-mail/accounts/{account['id']}/messages")
    assert listing.status_code == 200
    assert listing.json()["messages"][0]["has_attachments"] is True

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_decode_imap_utf7_handles_non_ascii_folder_names():
    from app.imap_mail_service import _decode_imap_utf7

    # Verified against a from-scratch modified-UTF-7 encoder (RFC 3501),
    # not just plausible-looking - "Ä" (U+00C4) base64-encodes to "AMQ".
    assert _decode_imap_utf7("Rechnungen/&AMQ--Ordner") == "Rechnungen/Ä-Ordner"
    assert _decode_imap_utf7("INBOX") == "INBOX"
    assert _decode_imap_utf7("Sent") == "Sent"


def test_parse_list_response_marks_noselect_folders():
    from app.imap_mail_service import _parse_list_response

    assert _parse_list_response(b'(\\HasNoChildren) "/" "INBOX"') == {"name": "INBOX", "selectable": True}
    assert _parse_list_response(b'(\\Noselect \\HasChildren) "/" "[Gmail]"') == {
        "name": "[Gmail]",
        "selectable": False,
    }
    assert _parse_list_response(b"not a list response") is None


def test_list_folders(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[], full_raw=b"")

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(f"/api/imap-mail/accounts/{account['id']}/folders")
    assert response.status_code == 200
    folders = response.json()["folders"]
    names = {f["name"]: f["selectable"] for f in folders}
    assert names == {"INBOX": True, "Sent": True, "[Gmail]": False}

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_list_messages_uses_requested_folder(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message())

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages", params={"folder": "Sent"}
        )
    assert response.status_code == 200
    assert fake_conn.select_calls[-1] == "Sent"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_get_message_includes_real_attachments(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message_with_attachment())

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        detail = it_auth_client.get(f"/api/imap-mail/accounts/{account['id']}/messages/1")
    assert detail.status_code == 200
    message = detail.json()["message"]
    assert message["has_attachments"] is True
    assert len(message["attachments"]) == 1
    assert message["attachments"][0]["filename"] == "invoice.pdf"
    assert message["attachments"][0]["content_type"] == "application/pdf"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_download_attachment_returns_file_content(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message_with_attachment())

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/attachments/0"
        )
    assert response.status_code == 200
    assert response.content == b"%PDF-1.4 fake pdf bytes"
    assert response.headers["content-type"] == "application/pdf"
    assert "invoice.pdf" in response.headers["content-disposition"]

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_download_attachment_invalid_index_404(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message_with_attachment())

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/attachments/5"
        )
    assert response.status_code == 404

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_summarize_requires_ai_configured(it_auth_client):
    account = _create_account(it_auth_client)
    response = it_auth_client.post(
        f"/api/imap-mail/accounts/{account['id']}/messages/1/summarize",
        json={"language": "de"},
    )
    assert response.status_code == 503
    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_draft_reply_requires_ai_configured(it_auth_client):
    account = _create_account(it_auth_client)
    response = it_auth_client.post(
        f"/api/imap-mail/accounts/{account['id']}/messages/1/draft-reply",
        json={"instructions": "", "language": "de"},
    )
    assert response.status_code == 503
    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_translate_message_requires_ai_configured(it_auth_client):
    account = _create_account(it_auth_client)
    response = it_auth_client.post(
        f"/api/imap-mail/accounts/{account['id']}/messages/1/translate",
        json={"target_language": "en"},
    )
    assert response.status_code == 503
    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_draft_reply_success(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message())

    with (
        patch("app.routes.imap_mail.ai_configured", return_value=True),
        patch("app.routes.imap_mail.draft_email_reply", return_value="Vielen Dank fuer Ihre Nachricht."),
        patch("app.imap_mail_service._connect", return_value=fake_conn),
    ):
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/draft-reply",
            json={"instructions": "kurz und freundlich", "language": "de"},
        )
    assert response.status_code == 200
    assert response.json()["reply"] == "Vielen Dank fuer Ihre Nachricht."

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_translate_message_success(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message())

    with (
        patch("app.routes.imap_mail.ai_configured", return_value=True),
        patch("app.routes.imap_mail.translate_email_body", return_value="Thank you for your message."),
        patch("app.imap_mail_service._connect", return_value=fake_conn),
    ):
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/translate",
            json={"target_language": "en"},
        )
    assert response.status_code == 200
    translation = response.json()["translation"]
    assert translation["body"] == "Thank you for your message."
    assert translation["body_type"] == "text"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_create_account_rejects_bad_credentials_without_saving(it_auth_client):
    from fastapi import HTTPException

    with patch(
        "app.imap_mail_service._connect",
        side_effect=HTTPException(status_code=502, detail="imap_login_failed"),
    ):
        response = it_auth_client.post(
            "/api/imap-mail/accounts",
            json={
                "label": "Wrong password",
                "host": "imap.strato.de",
                "port": 993,
                "use_ssl": True,
                "username": "info@carbonauten.com",
                "password": "wrong-password",
                "folder": "INBOX",
            },
        )
    assert response.status_code == 502

    listing = it_auth_client.get("/api/imap-mail/accounts")
    assert not any(entry["label"] == "Wrong password" for entry in listing.json()["accounts"])


def test_list_messages_forwards_search_term_to_imap(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=b"")

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages",
            params={"q": "Rechnung"},
        )
    assert response.status_code == 200
    assert fake_conn.search_calls, "expected at least one uid('search', ...) call"
    criteria = fake_conn.search_calls[-1]
    assert "SUBJECT" in criteria
    assert '"Rechnung"' in criteria
    assert "FROM" in criteria

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_update_account_changes_fields_and_tests_connection(it_auth_client):
    account = _create_account(it_auth_client)

    with patch(
        "app.imap_mail_service._connect", return_value=FakeImapConnection(uids=[], full_raw=b"")
    ) as mock_connect:
        response = it_auth_client.put(
            f"/api/imap-mail/accounts/{account['id']}",
            json={
                "label": "Info (Strato) renamed",
                "host": "imap.strato.de",
                "port": 993,
                "use_ssl": True,
                "username": "info@carbonauten.com",
                "password": "",
                "folder": "Archive",
            },
        )
    assert response.status_code == 200
    updated = response.json()["account"]
    assert updated["label"] == "Info (Strato) renamed"
    assert updated["folder"] == "Archive"
    assert mock_connect.called  # the blank password still triggers a fail-fast test

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_update_account_rejects_bad_new_password_without_saving(it_auth_client):
    account = _create_account(it_auth_client)
    from fastapi import HTTPException

    with patch(
        "app.imap_mail_service._connect",
        side_effect=HTTPException(status_code=502, detail="imap_login_failed"),
    ):
        response = it_auth_client.put(
            f"/api/imap-mail/accounts/{account['id']}",
            json={
                "label": "Info (Strato)",
                "host": "imap.strato.de",
                "port": 993,
                "use_ssl": True,
                "username": "info@carbonauten.com",
                "password": "a-new-wrong-password",
                "folder": "INBOX",
            },
        )
    assert response.status_code == 502

    unchanged = it_auth_client.get("/api/imap-mail/accounts").json()["accounts"]
    assert any(entry["label"] == "Info (Strato)" for entry in unchanged)

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


# --- Search filters: body text, date range, unread-only, all-folders -------


def test_list_messages_search_body_uses_text_criterion(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message())

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages",
            params={"q": "Rechnung", "search_body": "true"},
        )
    assert response.status_code == 200
    criteria = fake_conn.search_calls[-1]
    assert "TEXT" in criteria
    assert '"Rechnung"' in criteria
    assert "SUBJECT" not in criteria

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_list_messages_date_range_and_unread_only(it_auth_client):
    account = _create_account(it_auth_client)
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=_build_raw_message())

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages",
            params={"date_from": "2024-01-01", "date_to": "2024-02-01", "unread_only": "true"},
        )
    assert response.status_code == 200
    criteria = fake_conn.search_calls[-1]
    assert "UNSEEN" in criteria
    assert "SINCE" in criteria
    assert "01-Jan-2024" in criteria
    assert "BEFORE" in criteria
    assert "01-Feb-2024" in criteria

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_list_messages_all_folders_merges_and_sorts_by_date(it_auth_client):
    account = _create_account(it_auth_client)
    inbox_raw = _build_raw_message_dated("Inbox Nachricht", "Mon, 01 Jan 2024 10:00:00 +0000")
    sent_raw = _build_raw_message_dated("Sent Nachricht", "Tue, 02 Jan 2024 10:00:00 +0000")
    fake_conn = FakeMultiFolderImapConnection({"INBOX": ([b"1"], inbox_raw), "Sent": ([b"2"], sent_raw)})

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        response = it_auth_client.get(
            f"/api/imap-mail/accounts/{account['id']}/messages",
            params={"folder": "all"},
        )
    assert response.status_code == 200
    messages = response.json()["messages"]
    assert [m["subject"] for m in messages] == ["Sent Nachricht", "Inbox Nachricht"]
    assert {m["folder"] for m in messages} == {"INBOX", "Sent"}
    assert set(fake_conn.select_calls) == {"INBOX", "Sent"}

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_get_message_includes_threading_headers(it_auth_client):
    account = _create_account(it_auth_client)
    raw = _build_raw_message_dated(
        "Thema", "Mon, 01 Jan 2024 10:00:00 +0000", message_id="<abc@test.de>", references="<zzz@test.de>"
    )
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=raw)

    with patch("app.imap_mail_service._connect", return_value=fake_conn):
        detail = it_auth_client.get(f"/api/imap-mail/accounts/{account['id']}/messages/1")
    assert detail.status_code == 200
    message = detail.json()["message"]
    assert message["message_id"] == "<abc@test.de>"
    assert message["references"] == "<zzz@test.de>"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


# --- Sending / replying ------------------------------------------------------


def test_editor_cannot_send_from_unknown_mailbox(auth_client):
    response = auth_client.post(
        "/api/imap-mail/accounts/some-id/send",
        json={"to": ["x@test.de"], "subject": "x", "body_text": "y"},
    )
    assert response.status_code == 404


def test_send_message_success(it_auth_client):
    account = _create_account(it_auth_client)  # imap.strato.de, use_ssl=True -> derives smtp.strato.de:465 SSL

    with patch("app.smtp_mail_service.smtplib.SMTP_SSL") as mock_smtp_ssl:
        mock_client = mock_smtp_ssl.return_value
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/send",
            json={"to": ["someone@example.com"], "subject": "Hallo", "body_text": "Testtext"},
        )
    assert response.status_code == 202
    mock_smtp_ssl.assert_called_once_with("smtp.strato.de", 465, timeout=15)
    assert mock_client.login.call_args.args == ("info@carbonauten.com", "super-secret")
    assert mock_client.quit.called

    sent_message = mock_client.send_message.call_args.args[0]
    assert sent_message["To"] == "someone@example.com"
    assert sent_message["Subject"] == "Hallo"
    assert "info@carbonauten.com" in sent_message["From"]
    assert sent_message.get_content().strip() == "Testtext"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_send_message_with_cc_addresses_all_recipients(it_auth_client):
    account = _create_account(it_auth_client)

    with patch("app.smtp_mail_service.smtplib.SMTP_SSL") as mock_smtp_ssl:
        mock_client = mock_smtp_ssl.return_value
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/send",
            json={"to": ["a@test.de"], "cc": ["b@test.de"], "subject": "Hi", "body_text": "Text"},
        )
    assert response.status_code == 202
    sent_message = mock_client.send_message.call_args.args[0]
    assert sent_message["Cc"] == "b@test.de"
    to_addrs = mock_client.send_message.call_args.kwargs["to_addrs"]
    assert set(to_addrs) == {"a@test.de", "b@test.de"}

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_send_message_requires_at_least_one_recipient(it_auth_client):
    account = _create_account(it_auth_client)
    response = it_auth_client.post(
        f"/api/imap-mail/accounts/{account['id']}/send",
        json={"to": [], "subject": "x", "body_text": "y"},
    )
    assert response.status_code == 422

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_send_message_fails_when_smtp_cannot_be_derived(it_auth_client):
    with patch("app.imap_mail_service._connect", return_value=FakeImapConnection(uids=[], full_raw=b"")):
        response = it_auth_client.post(
            "/api/imap-mail/accounts",
            json={
                "label": "Custom host",
                "host": "mail.example.com",
                "port": 993,
                "use_ssl": True,
                "username": "someone@example.com",
                "password": "secret12345",
                "folder": "INBOX",
            },
        )
    assert response.status_code == 201
    account = response.json()["account"]

    response = it_auth_client.post(
        f"/api/imap-mail/accounts/{account['id']}/send",
        json={"to": ["x@test.de"], "subject": "Hi", "body_text": "Text"},
    )
    assert response.status_code == 400

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_send_message_respects_explicit_smtp_override(it_auth_client):
    with patch("app.imap_mail_service._connect", return_value=FakeImapConnection(uids=[], full_raw=b"")):
        response = it_auth_client.post(
            "/api/imap-mail/accounts",
            json={
                "label": "Custom SMTP",
                "host": "imap.strato.de",
                "port": 993,
                "use_ssl": True,
                "username": "info@carbonauten.com",
                "password": "super-secret",
                "folder": "INBOX",
                "smtp_host": "smtp.example.org",
                "smtp_port": 587,
                "smtp_use_ssl": False,
            },
        )
    assert response.status_code == 201
    account = response.json()["account"]
    assert account["smtp_host"] == "smtp.example.org"

    with patch("app.smtp_mail_service.smtplib.SMTP") as mock_smtp:
        mock_client = mock_smtp.return_value
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/send",
            json={"to": ["x@test.de"], "subject": "Hi", "body_text": "Text"},
        )
    assert response.status_code == 202
    mock_smtp.assert_called_once_with("smtp.example.org", 587, timeout=15)
    assert mock_client.starttls.called

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_reply_message_sets_rfc5322_threading_headers(it_auth_client):
    account = _create_account(it_auth_client)
    raw = _build_raw_message_dated(
        "Frage zum Angebot",
        "Mon, 01 Jan 2024 10:00:00 +0000",
        message_id="<orig123@test.de>",
    )
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=raw)

    with (
        patch("app.imap_mail_service._connect", return_value=fake_conn),
        patch("app.smtp_mail_service.smtplib.SMTP_SSL") as mock_smtp_ssl,
    ):
        mock_client = mock_smtp_ssl.return_value
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/reply",
            json={"body_text": "Vielen Dank, hier die Antwort."},
        )
    assert response.status_code == 202
    sent_message = mock_client.send_message.call_args.args[0]
    assert sent_message["Subject"] == "Re: Frage zum Angebot"
    assert sent_message["In-Reply-To"] == "<orig123@test.de>"
    assert sent_message["References"] == "<orig123@test.de>"
    # original sender ("Sender <sender@test.de>" per _build_raw_message_dated) becomes the reply recipient
    assert sent_message["To"] == "sender@test.de"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_reply_message_does_not_double_prefix_subject(it_auth_client):
    account = _create_account(it_auth_client)
    raw = _build_raw_message_dated(
        "Re: Frage zum Angebot",
        "Mon, 01 Jan 2024 10:00:00 +0000",
        message_id="<orig456@test.de>",
        references="<root@test.de>",
    )
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=raw)

    with (
        patch("app.imap_mail_service._connect", return_value=fake_conn),
        patch("app.smtp_mail_service.smtplib.SMTP_SSL") as mock_smtp_ssl,
    ):
        mock_client = mock_smtp_ssl.return_value
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/reply",
            json={"body_text": "Noch eine Antwort."},
        )
    assert response.status_code == 202
    sent_message = mock_client.send_message.call_args.args[0]
    assert sent_message["Subject"] == "Re: Frage zum Angebot"
    assert sent_message["References"] == "<root@test.de> <orig456@test.de>"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_reply_message_with_explicit_to_and_cc_override(it_auth_client):
    account = _create_account(it_auth_client)
    raw = _build_raw_message_dated(
        "Frage", "Mon, 01 Jan 2024 10:00:00 +0000", message_id="<orig789@test.de>"
    )
    fake_conn = FakeImapConnection(uids=[b"1"], full_raw=raw)

    with (
        patch("app.imap_mail_service._connect", return_value=fake_conn),
        patch("app.smtp_mail_service.smtplib.SMTP_SSL") as mock_smtp_ssl,
    ):
        mock_client = mock_smtp_ssl.return_value
        response = it_auth_client.post(
            f"/api/imap-mail/accounts/{account['id']}/messages/1/reply",
            json={
                "body_text": "Antwort an alle.",
                "to": ["override@test.de"],
                "cc": ["cc1@test.de", "cc2@test.de"],
            },
        )
    assert response.status_code == 202
    sent_message = mock_client.send_message.call_args.args[0]
    assert sent_message["To"] == "override@test.de"
    assert sent_message["Cc"] == "cc1@test.de, cc2@test.de"

    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_test_saved_account_uses_stored_credentials(it_auth_client):
    account = _create_account(it_auth_client)
    seen = {}

    def fake_connect(creds):
        seen["username"] = creds.username
        seen["password"] = creds.password
        return FakeImapConnection(uids=[], full_raw=b"")

    with patch("app.imap_mail_service._connect", side_effect=fake_connect):
        response = it_auth_client.post(f"/api/imap-mail/accounts/{account['id']}/test")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "error": None}
    # The stored (encrypted) password is decrypted for the check - the UI
    # never has to send it again.
    assert seen == {"username": "info@carbonauten.com", "password": "super-secret"}
    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_test_saved_account_reports_login_failure(it_auth_client):
    from fastapi import HTTPException

    account = _create_account(it_auth_client)
    with patch(
        "app.imap_mail_service._connect",
        side_effect=HTTPException(status_code=502, detail="imap_login_failed"),
    ):
        response = it_auth_client.post(f"/api/imap-mail/accounts/{account['id']}/test")
    assert response.status_code == 200
    assert response.json() == {"ok": False, "error": "imap_login_failed"}
    it_auth_client.delete(f"/api/imap-mail/accounts/{account['id']}")


def test_editor_cannot_test_unknown_saved_account(auth_client):
    response = auth_client.post("/api/imap-mail/accounts/does-not-matter/test")
    assert response.status_code == 404


def _create_named_account(it_auth_client, username: str, label: str | None = None) -> dict:
    with patch("app.imap_mail_service._connect", return_value=FakeImapConnection(uids=[], full_raw=b"")):
        response = it_auth_client.post(
            "/api/imap-mail/accounts",
            json={
                "label": label or username,
                "host": "imap.strato.de",
                "port": 993,
                "use_ssl": True,
                "username": username,
                "password": "super-secret",
                "folder": "INBOX",
            },
        )
    assert response.status_code == 201, response.text
    return response.json()["account"]


def _create_imap_user(it_auth_client, email: str) -> None:
    created = it_auth_client.post(
        "/api/user/users",
        json={
            "email": email,
            "name": email.split("@")[0],
            "password": "password123",
            "role": "editor",
        },
    )
    assert created.status_code == 200, created.text


def test_mailbox_access_helpers():
    from app.imap_access import mailbox_kind, user_can_manage_mailboxes, user_can_use_mailbox

    torsten = {"role": "editor", "email": "torsten.becker@elphen.ag"}
    christoph = {"role": "editor", "email": "christoph.hiemer@carbonauten.com"}
    other = {"role": "editor", "email": "demo@example.com"}
    it_master = {"role": "it_master", "email": "mike@elphen.ag"}

    assert mailbox_kind(torsten["email"], "torsten.becker@carbonauten.com") == "own"
    assert mailbox_kind(torsten["email"], "info@elphen.ag") == "info"
    assert mailbox_kind(torsten["email"], "noreply@elphen.ag") == "other"
    assert user_can_use_mailbox(torsten, "torsten.becker@elphen.ag")
    assert user_can_use_mailbox(torsten, "info@carbonauten.com")
    assert user_can_use_mailbox(christoph, "info@elphen.ag")
    assert not user_can_use_mailbox(torsten, "noreply@elphen.ag")
    assert not user_can_use_mailbox(torsten, "christoph.hiemer@elphen.ag")
    assert not user_can_use_mailbox(other, "info@carbonauten.com")
    assert user_can_use_mailbox(it_master, "noreply@elphen.ag")
    assert user_can_use_mailbox(it_master, "info@carbonauten.com")
    assert user_can_manage_mailboxes(it_master)
    assert not user_can_manage_mailboxes(torsten)


def test_editor_sees_own_and_info_mailboxes_only(it_auth_client):
    info = _create_named_account(it_auth_client, "info@carbonauten.com", "Info")
    own = _create_named_account(it_auth_client, "torsten.becker@elphen.ag", "Torsten")
    other = _create_named_account(it_auth_client, "noreply@elphen.ag", "Noreply")
    foreign = _create_named_account(it_auth_client, "christoph.hiemer@elphen.ag", "Christoph")

    listing_it = it_auth_client.get("/api/imap-mail/accounts")
    assert listing_it.status_code == 200
    it_usernames = {entry["username"] for entry in listing_it.json()["accounts"]}
    assert {"info@carbonauten.com", "torsten.becker@elphen.ag", "noreply@elphen.ag", "christoph.hiemer@elphen.ag"} <= it_usernames

    _create_imap_user(it_auth_client, "torsten.becker@elphen.ag")
    login = it_auth_client.post(
        "/api/auth/login",
        json={"email": "torsten.becker@elphen.ag", "password": "password123"},
    )
    assert login.status_code == 200

    listing = it_auth_client.get("/api/imap-mail/accounts")
    assert listing.status_code == 200
    accounts = listing.json()["accounts"]
    usernames = {entry["username"] for entry in accounts}
    kinds = {entry["username"]: entry["kind"] for entry in accounts}
    assert usernames == {"info@carbonauten.com", "torsten.becker@elphen.ag"}
    assert kinds["info@carbonauten.com"] == "info"
    assert kinds["torsten.becker@elphen.ag"] == "own"

    denied_list = it_auth_client.get(f"/api/imap-mail/accounts/{other['id']}/messages")
    assert denied_list.status_code == 403
    denied_foreign = it_auth_client.get(f"/api/imap-mail/accounts/{foreign['id']}/messages")
    assert denied_foreign.status_code == 403

    create_denied = it_auth_client.post(
        "/api/imap-mail/accounts",
        json={
            "label": "Nope",
            "host": "imap.strato.de",
            "username": "extra@elphen.ag",
            "password": "x",
        },
    )
    assert create_denied.status_code == 403
    delete_denied = it_auth_client.delete(f"/api/imap-mail/accounts/{info['id']}")
    assert delete_denied.status_code == 403

    with patch("app.smtp_mail_service.smtplib.SMTP_SSL") as mock_smtp_ssl:
        mock_client = mock_smtp_ssl.return_value
        sent = it_auth_client.post(
            f"/api/imap-mail/accounts/{info['id']}/send",
            json={"to": ["someone@example.com"], "subject": "Hallo", "body_text": "Von Info"},
        )
        sent_own = it_auth_client.post(
            f"/api/imap-mail/accounts/{own['id']}/send",
            json={"to": ["someone@example.com"], "subject": "Hallo", "body_text": "Von Torsten"},
        )
        blocked = it_auth_client.post(
            f"/api/imap-mail/accounts/{other['id']}/send",
            json={"to": ["someone@example.com"], "subject": "Hallo", "body_text": "Nein"},
        )
    assert sent.status_code == 202
    assert sent_own.status_code == 202
    assert blocked.status_code == 403
    assert mock_client.login.call_args_list[0].args[0] == "info@carbonauten.com"
    assert mock_client.login.call_args_list[1].args[0] == "torsten.becker@elphen.ag"


def test_other_editor_does_not_see_info_mailboxes(it_auth_client):
    info = _create_named_account(it_auth_client, "info@carbonauten.com", "Info")
    own = _create_named_account(it_auth_client, "anna.schmidt@elphen.ag", "Anna")
    _create_imap_user(it_auth_client, "anna.schmidt@elphen.ag")

    login = it_auth_client.post(
        "/api/auth/login",
        json={"email": "anna.schmidt@elphen.ag", "password": "password123"},
    )
    assert login.status_code == 200

    listing = it_auth_client.get("/api/imap-mail/accounts")
    assert listing.status_code == 200
    usernames = {entry["username"] for entry in listing.json()["accounts"]}
    assert usernames == {"anna.schmidt@elphen.ag"}

    denied = it_auth_client.get(f"/api/imap-mail/accounts/{info['id']}/messages")
    assert denied.status_code == 403
    assert own["username"] == "anna.schmidt@elphen.ag"
