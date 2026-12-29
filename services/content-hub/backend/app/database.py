from __future__ import annotations

import logging
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Generator, Optional
from uuid import uuid4

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, create_engine, event, func, select, text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

logger = logging.getLogger(__name__)

_engine = None
_SessionLocal = None


class Base(DeclarativeBase):
    pass


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    title: Mapped[str] = mapped_column(String(500), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    template: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    scheduled_publish_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    review_comment: Mapped[str] = mapped_column(Text, default="")
    author_id: Mapped[str] = mapped_column(String(100))
    author_name: Mapped[str] = mapped_column(String(200))
    author_email: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class FileAsset(Base):
    __tablename__ = "file_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    original_name: Mapped[str] = mapped_column(String(500))
    stored_name: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str] = mapped_column(String(200), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    folder: Mapped[str] = mapped_column(String(200), default="general")
    folder_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    storage_path: Mapped[str] = mapped_column(String(1000))
    # Set for files uploaded via the IT-Master "master documents" upload (storage_path
    # is then the "db://postgres" sentinel); NULL for files in local disk/OSS storage.
    content: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    uploaded_by_id: Mapped[str] = mapped_column(String(100))
    uploaded_by_name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class FileVersion(Base):
    """A past snapshot of a FileAsset's content, taken right before each
    WOPI (Collabora) save overwrites it - see wopi_service.put_file(). The
    snapshot bytes are always stored inline here regardless of the live
    file's own storage backend (disk/OSS/db), so restoring or downloading
    an old version never depends on the live file's current storage_path."""

    __tablename__ = "file_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    file_id: Mapped[str] = mapped_column(String(36), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    original_name: Mapped[str] = mapped_column(String(500), default="")
    content_type: Mapped[str] = mapped_column(String(200), default="application/octet-stream")
    changed_by_id: Mapped[str] = mapped_column(String(100), default="")
    changed_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DocumentSignature(Base):
    __tablename__ = "document_signatures"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    file_asset_id: Mapped[str] = mapped_column(String(36), index=True)
    # Set once Documenso's DOCUMENT_COMPLETED webhook has fired and the signed
    # PDF has been stored as a new FileAsset (the original stays untouched).
    signed_file_asset_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    documenso_envelope_id: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|completed|rejected|cancelled
    signer_email: Mapped[str] = mapped_column(String(200), default="")
    signer_name: Mapped[str] = mapped_column(String(200), default="")
    signing_token: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class FileFolder(Base):
    __tablename__ = "file_folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100))
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class UserAccount(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    entra_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(30), default="editor")
    role_source: Mapped[str] = mapped_column(String(20), default="manual")
    department_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="en")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    can_manage_shop: Mapped[bool] = mapped_column(Boolean, default=False)
    can_approve_certificates: Mapped[bool] = mapped_column(Boolean, default=False)
    can_approve_articles: Mapped[bool] = mapped_column(Boolean, default=False)
    can_manage_employees: Mapped[bool] = mapped_column(Boolean, default=False)
    can_manage_m365: Mapped[bool] = mapped_column(Boolean, default=False)
    can_manage_mail_server: Mapped[bool] = mapped_column(Boolean, default=False)
    can_manage_imap: Mapped[bool] = mapped_column(Boolean, default=False)
    can_manage_devices: Mapped[bool] = mapped_column(Boolean, default=False)
    can_view_audit_log: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class UserInvite(Base):
    __tablename__ = "user_invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    email: Mapped[str] = mapped_column(String(200), index=True)
    role: Mapped[str] = mapped_column(String(30), default="editor")
    department_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    invited_by_id: Mapped[str] = mapped_column(String(100))
    invited_by_name: Mapped[str] = mapped_column(String(200))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class EntraGroupRoleMapping(Base):
    """Maps an Entra ID (Azure AD) security group to a platform role.

    On login, a user's Entra group memberships are matched against these
    mappings to auto-assign a role (see entra_group_service.resolve_role_from_groups).
    """

    __tablename__ = "entra_group_role_mappings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    entra_group_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    entra_group_name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class PublishSettings(Base):
    __tablename__ = "publish_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: "default")
    teams_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    teams_team_id: Mapped[str] = mapped_column(String(100), default="")
    teams_channel_id: Mapped[str] = mapped_column(String(100), default="")
    outlook_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    outlook_sender_id: Mapped[str] = mapped_column(String(200), default="")
    notion_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    notion_database_id: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class PlatformEntraSettings(Base):
    """Optional IT-Master Entra app registration when AZURE_* env vars are unset."""

    __tablename__ = "platform_entra_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: "default")
    tenant_id: Mapped[str] = mapped_column(String(100), default="")
    client_id: Mapped[str] = mapped_column(String(100), default="")
    client_secret_enc: Mapped[str] = mapped_column(Text, default="")
    updated_by_id: Mapped[str] = mapped_column(String(100), default="")
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class PlatformMailcowSettings(Base):
    """Optional IT-Master Mailcow API config when MAILCOW_* env vars are unset."""

    __tablename__ = "platform_mailcow_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: "default")
    api_url: Mapped[str] = mapped_column(String(500), default="")
    api_key_enc: Mapped[str] = mapped_column(Text, default="")
    default_domain: Mapped[str] = mapped_column(String(200), default="")
    updated_by_id: Mapped[str] = mapped_column(String(100), default="")
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class PlatformStratoSettings(Base):
    """IT-Master-stored Strato customer-login credentials, used only to drive
    the browser-automation mailbox-creation flow (strato_automation_service.py).

    Unlike the Mailcow/Entra API configs, this is a full account login
    (domains, billing, every mailbox) rather than a scoped API key - storing
    it is a materially bigger blast radius if the encryption key or DB were
    ever compromised. Encrypted at rest via the same mechanism as other
    stored secrets; kept in its own table so it's easy to audit/clear
    independently of everything else."""

    __tablename__ = "platform_strato_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: "default")
    customer_number: Mapped[str] = mapped_column(String(100), default="")
    password_enc: Mapped[str] = mapped_column(Text, default="")
    # Comma/newline-separated domains the IT-Master knows exist on this Strato
    # account. Strato has no API to list them, and the browser-automation
    # flow above is explicitly untested against a live account, so this is a
    # manually maintained hint for the domain picker rather than anything
    # scraped live - see strato_config_service.py.
    domains: Mapped[str] = mapped_column(Text, default="")
    updated_by_id: Mapped[str] = mapped_column(String(100), default="")
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class IntegrationConnection(Base):
    __tablename__ = "integration_connections"

    provider: Mapped[str] = mapped_column(String(50), primary_key=True)
    access_token_enc: Mapped[str] = mapped_column(Text, default="")
    refresh_token_enc: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    account_label: Mapped[str] = mapped_column(String(300), default="")
    connected_by_id: Mapped[str] = mapped_column(String(100), default="")
    connected_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class UserIntegration(Base):
    """Per-user OAuth connections (e.g. personal Outlook calendar + mail)."""

    __tablename__ = "user_integrations"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_user_integrations_user_provider"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(String(100), index=True)
    provider: Mapped[str] = mapped_column(String(50), index=True)
    access_token_enc: Mapped[str] = mapped_column(Text, default="")
    refresh_token_enc: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    account_label: Mapped[str] = mapped_column(String(300), default="")
    calendar_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    mail_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class WordPressSite(Base):
    """A WordPress site managed through its own REST API (wp-json/), using a
    WP Application Password (core WordPress feature since 5.6) - separate
    from the Strato hosting-provider browser automation in
    strato_login_session.py, which only covers *installing* a site, not
    managing one that's already running (WordPress itself publishes a real,
    documented API for that - no browser automation needed). Manually
    registered (URL + WP username + Application Password) rather than
    auto-discovered, same reasoning as ImapMailAccount below."""

    __tablename__ = "wordpress_sites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    label: Mapped[str] = mapped_column(String(200), default="")
    base_url: Mapped[str] = mapped_column(String(500), default="")
    username: Mapped[str] = mapped_column(String(200), default="")
    app_password_enc: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[str] = mapped_column(String(100), default="")
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )


class Meeting(Base):
    """A Jitsi Meet video-call room created from the platform. Jitsi needs no
    server-side auth for the public meet.jit.si instance, so this table only
    tracks *who created which room when*, letting colleagues see active/recent
    calls and join with one click - no credentials stored."""

    __tablename__ = "meetings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    room_name: Mapped[str] = mapped_column(String(200), unique=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    created_by_id: Mapped[str] = mapped_column(String(100), default="")
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )
    # Null for an instant/ad-hoc call (the original use case); set for a
    # meeting scheduled ahead of time via the "Meeting planen" form, which
    # also drives the .ics download and, when the organizer has Outlook
    # connected, a real Outlook calendar invite to attendees.
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # "scheduled" | "cancelled" - cancelling a meeting is a soft delete
    # (the row and its attendees stay around) rather than a hard delete, so
    # it keeps showing up in history/audit contexts.
    status: Mapped[str] = mapped_column(String(20), default="scheduled")
    description: Mapped[str] = mapped_column(Text, default="")
    # Pre-meeting agenda, edited the same way as title/description (only
    # while the meeting is still editable - see _assert_editable).
    agenda: Mapped[str] = mapped_column(Text, default="")
    # Post-meeting notes/minutes. Unlike every other field, these can be
    # added or changed at any time, including after the meeting has started,
    # ended, or even been cancelled - see set_meeting_notes, which
    # deliberately skips _assert_editable.
    notes: Mapped[str] = mapped_column(Text, default="")
    # IANA zone the organizer picked the meeting in (e.g. "Europe/Berlin");
    # scheduled_at itself always stays UTC - this is only used to render the
    # "configured time" alongside each viewer's own local time.
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    # Set once an Outlook calendar event / mailbox.org CalDAV invite has been
    # created for this meeting, so a later edit/cancel can update or cancel
    # that same external event instead of creating a new one.
    outlook_event_id: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    mailbox_org_event_uid: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    # Recurring meetings are materialized as one ordinary Meeting row per
    # occurrence (not a single row with native RRULE/calendar recurrence) -
    # see meeting_service.generate_occurrence_datetimes for why. NULL on all
    # three columns means "standalone meeting", the default for every
    # pre-existing row. recurrence_id is indexed since "this and all
    # following" update/cancel operations query by it frequently.
    recurrence_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    # Simple human-readable label ("DAILY"/"WEEKLY"/"BIWEEKLY"/"MONTHLY"), not
    # full RRULE syntax - each occurrence is just its own single meeting, so
    # there's no native recurrence object to describe.
    recurrence_rule: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # 0-based position within the series, used to implement "this and all
    # following" (recurrence_index >= this meeting's index).
    recurrence_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Set once the APScheduler reminder job (see main.py/meeting_service.py)
    # has made its one attempt - successful, skipped (no mail integration
    # connected) or failed alike - to email the organizer/attendees ahead of
    # scheduled_at. NULL means "not yet attempted", the filter
    # find_meetings_needing_reminder uses so a later tick never re-sends.
    reminder_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    attendees: Mapped[list["MeetingAttendee"]] = relationship(cascade="all, delete-orphan")


class MeetingAttendee(Base):
    """One invited attendee e-mail for a scheduled Meeting, kept as its own
    row (rather than a comma-separated column) so attendees can be diffed on
    edit and so each invite is individually auditable."""

    __tablename__ = "meeting_attendees"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    # "pending" | "accepted" | "declined" | "tentative" - set by the attendee
    # themselves via the token-link RSVP page (routes/meetings.py's public
    # rsvp endpoints), never by the organizer.
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # Unique, unguessable token identifying this one attendee row, used by
    # the public (unauthenticated) RSVP link mailed to them - same
    # token-in-URL pattern as routes/shop.py's order access_token and
    # routes/auth.py's invite token. Generated once, at insert time, and
    # never changes or needs to be looked up any other way.
    response_token: Mapped[str] = mapped_column(String(64), unique=True, index=True)


class ImapMailAccount(Base):
    """IT-Master-configured IMAP mailbox (e.g. a Strato-hosted address) shown
    read-only inside the platform. Unlike Outlook (OAuth2/Graph), providers
    like Strato publish no REST API - only IMAP/SMTP - so this stores plain
    basic-auth credentials (password encrypted) instead of OAuth tokens."""

    __tablename__ = "imap_mail_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    label: Mapped[str] = mapped_column(String(200), default="")
    host: Mapped[str] = mapped_column(String(300), default="")
    port: Mapped[int] = mapped_column(Integer, default=993)
    use_ssl: Mapped[bool] = mapped_column(Boolean, default=True)
    username: Mapped[str] = mapped_column(String(300), default="")
    password_enc: Mapped[str] = mapped_column(Text, default="")
    folder: Mapped[str] = mapped_column(String(200), default="INBOX")
    # Explicit SMTP override for sending (see smtp_mail_service.py) - all three
    # stay NULL unless an IT-Master sets them, since most providers (Strato
    # included) can be guessed from the IMAP host/port (imap.* -> smtp.*,
    # SSL/port mirrors the IMAP SSL choice). Only needed when that guess is
    # wrong, e.g. a provider with an unrelated SMTP hostname.
    smtp_host: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    smtp_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    smtp_use_ssl: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    created_by_id: Mapped[str] = mapped_column(String(100), default="")
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )


class Publication(Base):
    __tablename__ = "publications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    resource_type: Mapped[str] = mapped_column(String(50), default="article")
    resource_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(500), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    published_by_id: Mapped[str] = mapped_column(String(100))
    published_by_name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class PublicationDelivery(Base):
    __tablename__ = "publication_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    publication_id: Mapped[str] = mapped_column(String(36), index=True)
    channel: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    external_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class Certificate(Base):
    __tablename__ = "certificates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(50), default="compliance")
    issuer: Mapped[str] = mapped_column(String(500), default="")
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date] = mapped_column(Date)
    renewal_in_progress: Mapped[bool] = mapped_column(Boolean, default=False)
    renewal_approval_status: Mapped[str] = mapped_column(String(30), default="none")
    renewal_review_comment: Mapped[str] = mapped_column(Text, default="")
    responsible_name: Mapped[str] = mapped_column(String(200), default="")
    responsible_email: Mapped[str] = mapped_column(String(200), default="")
    escalate_email: Mapped[str] = mapped_column(String(200), default="")
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    reminder_90_sent_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reminder_60_sent_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reminder_30_sent_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    file_asset_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    fingerprint: Mapped[str] = mapped_column(String(128), default="", index=True)
    external_source: Mapped[str] = mapped_column(String(50), default="")  # ssl_file|letsencrypt|key_vault
    external_id: Mapped[str] = mapped_column(String(200), default="", index=True)
    created_by_id: Mapped[str] = mapped_column(String(100))
    created_by_name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    direction: Mapped[str] = mapped_column(String(20), default="pull")
    status: Mapped[str] = mapped_column(String(20), default="success")
    article_count: Mapped[int] = mapped_column(Integer, default=0)
    certificate_count: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    entity_type: Mapped[str] = mapped_column(String(50), index=True)
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(50), index=True)
    actor_id: Mapped[str] = mapped_column(String(100))
    actor_name: Mapped[str] = mapped_column(String(200))
    actor_email: Mapped[str] = mapped_column(String(200), default="")
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WebsitePageView(Base):
    """One cookie-less page view reported by a public website (e.g. elphen.ag).

    Deliberately stores no IP address, user agent or cookie id. ``visitor_hash`` is
    sha256(daily-rotating salt + ip + user agent): it lets us count unique visitors
    within one day but cannot be linked across days or reversed to a person.
    """

    __tablename__ = "website_page_views"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    site: Mapped[str] = mapped_column(String(100), index=True)
    path: Mapped[str] = mapped_column(String(500))
    lang: Mapped[str] = mapped_column(String(10), default="")
    referrer_host: Mapped[str] = mapped_column(String(200), default="")
    visitor_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class ContentEmbedding(Base):
    """Cached text embedding for one article/file/certificate, used for semantic search.

    text_hash lets embed_text_for_entity() skip re-calling the embeddings API when the
    source text hasn't changed since the last index run.
    """

    __tablename__ = "content_embeddings"
    __table_args__ = (UniqueConstraint("entity_type", "entity_id", name="uq_content_embeddings_entity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    entity_type: Mapped[str] = mapped_column(String(20), index=True)
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    text_hash: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100), default="")
    embedding: Mapped[str] = mapped_column(Text)  # JSON-encoded list[float]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ContentRevision(Base):
    __tablename__ = "content_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    entity_type: Mapped[str] = mapped_column(String(30), index=True)
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    changed_by_id: Mapped[str] = mapped_column(String(100), default="")
    changed_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Product(Base):
    """Shop product managed in the platform, sold on the public FuckCo2 storefront."""

    __tablename__ = "products"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(500))
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    short_description: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    price_cents: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    sku: Mapped[str] = mapped_column(String(100), default="")
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    image_file_asset_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    stock_qty: Mapped[int] = mapped_column(Integer, default=0)
    track_inventory: Mapped[bool] = mapped_column(Boolean, default=False)
    vat_rate_bps: Mapped[int] = mapped_column(Integer, default=1900)  # 19.00%
    created_by_id: Mapped[str] = mapped_column(String(100), default="")
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ShopCustomer(Base):
    """Public FuckCo2 shop customer account (separate from platform employees)."""

    __tablename__ = "shop_customers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(10), default="en")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    co2_credit_balance: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ShopCreditLedger(Base):
    __tablename__ = "shop_credit_ledger"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    customer_id: Mapped[str] = mapped_column(String(36), index=True)
    order_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    delta_credits: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(String(50), default="order_paid")  # order_paid|adjust|redeem
    note: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DiscountCode(Base):
    """Admin-managed shop discount/coupon code, redeemed at checkout."""

    __tablename__ = "shop_discount_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)  # stored uppercase
    discount_type: Mapped[str] = mapped_column(String(20), default="percent")  # percent|fixed
    percent_off_bps: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 1000 = 10.00%
    amount_off_cents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    min_order_cents: Mapped[int] = mapped_column(Integer, default=0)
    max_redemptions: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # None = unlimited
    redemption_count: Mapped[int] = mapped_column(Integer, default=0)
    valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[str] = mapped_column(String(100), default="")
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ShopOrder(Base):
    __tablename__ = "shop_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    order_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    access_token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending")  # pending|awaiting_payment|paid|fulfilled|cancelled
    payment_method: Mapped[str] = mapped_column(String(30), default="stripe")  # stripe|invoice
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    subtotal_cents: Mapped[int] = mapped_column(Integer, default=0)
    shipping_cents: Mapped[int] = mapped_column(Integer, default=0)
    vat_cents: Mapped[int] = mapped_column(Integer, default=0)
    total_cents: Mapped[int] = mapped_column(Integer, default=0)
    customer_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    customer_email: Mapped[str] = mapped_column(String(200))
    customer_name: Mapped[str] = mapped_column(String(200))
    customer_phone: Mapped[str] = mapped_column(String(50), default="")
    company: Mapped[str] = mapped_column(String(200), default="")
    address_line1: Mapped[str] = mapped_column(String(300), default="")
    address_line2: Mapped[str] = mapped_column(String(300), default="")
    postal_code: Mapped[str] = mapped_column(String(30), default="")
    city: Mapped[str] = mapped_column(String(120), default="")
    country: Mapped[str] = mapped_column(String(2), default="DE")
    notes: Mapped[str] = mapped_column(Text, default="")
    discount_code: Mapped[str] = mapped_column(String(50), default="")
    discount_cents: Mapped[int] = mapped_column(Integer, default=0)
    credits_earned: Mapped[int] = mapped_column(Integer, default=0)
    credits_awarded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    stripe_session_id: Mapped[str] = mapped_column(String(200), default="")
    stripe_payment_intent: Mapped[str] = mapped_column(String(200), default="")
    shipping_carrier: Mapped[str] = mapped_column(String(80), default="")
    tracking_number: Mapped[str] = mapped_column(String(120), default="")
    tracking_url: Mapped[str] = mapped_column(String(500), default="")
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    fulfilled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ShopOrderItem(Base):
    __tablename__ = "shop_order_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    order_id: Mapped[str] = mapped_column(String(36), index=True)
    product_id: Mapped[str] = mapped_column(String(36), index=True)
    product_name: Mapped[str] = mapped_column(String(500))
    product_sku: Mapped[str] = mapped_column(String(100), default="")
    unit_price_cents: Mapped[int] = mapped_column(Integer, default=0)
    vat_rate_bps: Mapped[int] = mapped_column(Integer, default=1900)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    line_total_cents: Mapped[int] = mapped_column(Integer, default=0)


class ShopReturn(Base):
    """Customer return / Gutschrift request for a shop order."""

    __tablename__ = "shop_returns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    return_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    order_id: Mapped[str] = mapped_column(String(36), index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="requested")  # requested|approved|rejected|completed
    reason: Mapped[str] = mapped_column(String(80), default="other")
    customer_note: Mapped[str] = mapped_column(Text, default="")
    admin_note: Mapped[str] = mapped_column(Text, default="")
    refund_method: Mapped[str] = mapped_column(String(40), default="credit_note")  # credit_note|manual
    credits_reversed: Mapped[int] = mapped_column(Integer, default=0)
    inventory_restored: Mapped[bool] = mapped_column(Boolean, default=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_id: Mapped[str] = mapped_column(String(100), default="")
    resolved_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ReputationMention(Base):
    """Public web mention of carbonauten / FuckCo2 found by the reputation crawler."""

    __tablename__ = "reputation_mentions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    url: Mapped[str] = mapped_column(String(800), unique=True, index=True)
    canonical_url: Mapped[str] = mapped_column(String(800), default="", index=True)
    title: Mapped[str] = mapped_column(String(500), default="")
    snippet: Mapped[str] = mapped_column(Text, default="")
    excerpt: Mapped[str] = mapped_column(Text, default="")
    source_host: Mapped[str] = mapped_column(String(200), default="", index=True)
    query: Mapped[str] = mapped_column(String(300), default="")
    channel: Mapped[str] = mapped_column(String(40), default="web")  # web|news|linkedin
    sentiment: Mapped[str] = mapped_column(String(20), default="neutral", index=True)  # negative|neutral|positive
    sentiment_score: Mapped[int] = mapped_column(Integer, default=0)
    sentiment_reasons: Mapped[str] = mapped_column(String(500), default="")
    language: Mapped[str] = mapped_column(String(10), default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ReputationDeletionRequest(Base):
    """Internal request to ask a publisher to take down a mention."""

    __tablename__ = "reputation_deletion_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    mention_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(30), default="requested", index=True)  # requested|sent|closed
    reason: Mapped[str] = mapped_column(String(40), default="other")  # gdpr|inaccurate|defamation|other
    notes: Mapped[str] = mapped_column(Text, default="")
    letter: Mapped[str] = mapped_column(Text, default="")
    publisher_email: Mapped[str] = mapped_column(String(200), default="")
    requested_by_id: Mapped[str] = mapped_column(String(100), default="")
    requested_by_name: Mapped[str] = mapped_column(String(200), default="")
    requested_by_email: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ReputationCrawlRun(Base):
    __tablename__ = "reputation_crawl_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    status: Mapped[str] = mapped_column(String(30), default="running")  # running|ok|failed
    queries: Mapped[int] = mapped_column(Integer, default=0)
    found: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    negative: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(500), default="")
    stats: Mapped[str] = mapped_column(Text, default="")  # JSON: per-source / unwrap counters
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ShopPageView(Base):
    """Consent-gated storefront page view for shop monitoring."""

    __tablename__ = "shop_page_views"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    path: Mapped[str] = mapped_column(String(500), index=True)
    referrer: Mapped[str] = mapped_column(String(500), default="")
    session_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    visitor_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="", index=True)
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    customer_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


BASELINE_REVISION = "0001_baseline"


def _alembic_config():
    from alembic.config import Config as AlembicConfig

    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "alembic"))
    return cfg


def run_migrations(engine) -> None:
    """Bring the schema up to date using Alembic.

    A brand-new database gets its tables from ``create_all()`` (equivalent to running
    every migration, but far faster -- tests spin up a fresh sqlite file per run) and
    is then stamped at "head" since its schema already matches. A database that has
    tables but predates Alembic (every deployment before this was introduced) is
    stamped at the baseline revision instead, then upgraded for anything added since.
    A database that already carries an alembic_version table just gets upgraded.
    """
    from alembic import command

    cfg = _alembic_config()
    inspector = sa_inspect(engine)
    has_version_table = inspector.has_table("alembic_version")
    has_existing_tables = any(inspector.has_table(table.name) for table in Base.metadata.sorted_tables)

    if has_version_table:
        with engine.connect() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
        return

    if has_existing_tables:
        with engine.connect() as connection:
            cfg.attributes["connection"] = connection
            command.stamp(cfg, BASELINE_REVISION)
            command.upgrade(cfg, "head")
        return

    Base.metadata.create_all(engine)
    with engine.connect() as connection:
        cfg.attributes["connection"] = connection
        command.stamp(cfg, "head")


DEFAULT_DEPARTMENTS: tuple[tuple[str, str, int], ...] = (
    ("IT", "it", 10),
    ("Marketing", "marketing", 20),
    ("Produktion", "production", 30),
    ("Vertrieb", "sales", 40),
    ("Verwaltung", "admin", 50),
)


def seed_default_departments(db: Session) -> None:
    existing = db.scalar(select(func.count()).select_from(Department)) or 0
    if existing:
        return
    for name, code, sort_order in DEFAULT_DEPARTMENTS:
        db.add(Department(name=name, code=code, sort_order=sort_order, is_active=True))
    db.commit()


def init_database(database_url: str, max_attempts: int = 10, retry_delay: float = 3.0) -> None:
    global _engine, _SessionLocal

    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine_kwargs = {"connect_args": connect_args, "future": True}
    if not is_sqlite:
        engine_kwargs["pool_pre_ping"] = True

    _engine = create_engine(database_url, **engine_kwargs)

    if is_sqlite:

        @event.listens_for(_engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            with _engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            run_migrations(_engine)
            _SessionLocal = sessionmaker(bind=_engine, autocommit=False, autoflush=False, future=True)
            with _SessionLocal() as db:
                seed_default_departments(db)
                from .user_service import ensure_initial_admin

                ensure_initial_admin(db)
                from .shop_customer_service import ensure_initial_shop_admin

                ensure_initial_shop_admin(db)
                from .file_folder_service import migrate_legacy_file_folders, seed_default_folders

                seed_default_folders(db)
                migrate_legacy_file_folders(db)
            logger.info("Database initialized")
            return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt == max_attempts:
                break
            logger.warning(
                "Database not ready (attempt %s/%s): %s",
                attempt,
                max_attempts,
                exc,
            )
            time.sleep(retry_delay)

    raise RuntimeError(f"Database connection failed after {max_attempts} attempts") from last_error


def reset_database() -> None:
    if _engine is not None:
        Base.metadata.drop_all(_engine)
        Base.metadata.create_all(_engine)


def get_db() -> Generator[Session, None, None]:
    if _SessionLocal is None:
        raise RuntimeError("Database not initialized")
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_upload_dir(upload_dir: str) -> Path:
    path = Path(upload_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path
