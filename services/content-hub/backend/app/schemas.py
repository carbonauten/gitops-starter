from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints, model_validator

# RFC 5321 caps a full email address at 320 characters; capping each
# attendee entry at that length (and the list itself to a sane size below)
# replaces the bound the old free-text `attendees: str = Field(max_length=...)`
# used to give for free before it became a `list[str]`.
AttendeeEmail = Annotated[str, StringConstraints(max_length=320)]


class ArticleCreate(BaseModel):
    title: str = Field(default="", max_length=500)
    content: str = ""
    status: Literal["draft"] = "draft"
    template: Optional[str] = None


class OutlookMailSaveRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=512)
    destination: Literal["article", "file", "both"] = "both"


class OutlookMailSummarizeRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=512)
    language: str = Field(default="de", pattern="^(de|en|zh-CN)$")


class EntraConfigSaveRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=100)
    client_id: str = Field(min_length=1, max_length=100)
    client_secret: str = Field(default="", max_length=500)


class SignalLinkCompleteRequest(BaseModel):
    accounts_before: list[str] = Field(default_factory=list)


class SignalSendRequest(BaseModel):
    to: str = Field(min_length=1, max_length=40)
    message: str = Field(min_length=1, max_length=4000)


class MeetingCreateRequest(BaseModel):
    title: str = Field(default="", max_length=300)


class MailboxOrgConnectRequest(BaseModel):
    email: str = Field(min_length=3, max_length=300)
    password: str = Field(min_length=1, max_length=300)


# Recurring meetings are materialized as individual meeting rows (see
# meeting_service.generate_occurrence_datetimes), each with its own
# Outlook/mailbox.org invite - MAX_RECURRENCE_OCCURRENCES caps how many of
# those a single request can generate, regardless of whether the caller
# expressed the end condition as `count` or `until`.
class RecurrenceSpec(BaseModel):
    freq: Literal["daily", "weekly", "biweekly", "monthly"]
    until: Optional[date] = None
    count: Optional[int] = Field(default=None, ge=1, le=52)

    @model_validator(mode="after")
    def _validate_end_condition(self) -> "RecurrenceSpec":
        if (self.until is None) == (self.count is None):
            raise ValueError("recurrence requires exactly one of 'until' or 'count', not both or neither")
        return self


class MeetingScheduleRequest(BaseModel):
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=4000)
    agenda: str = Field(default="", max_length=4000)
    scheduled_at: datetime
    duration_minutes: int = Field(default=30, ge=5, le=480)
    timezone: str = Field(default="UTC", max_length=64)
    attendees: list[AttendeeEmail] = Field(default_factory=list, max_length=50)
    recurrence: Optional[RecurrenceSpec] = None

    @model_validator(mode="after")
    def _validate_recurrence_cap(self) -> "MeetingScheduleRequest":
        # `count` is already capped at the schema level above (le=52); only
        # `until` needs a runtime check, since how many occurrences it
        # implies depends on scheduled_at/timezone/freq.
        if self.recurrence is not None and self.recurrence.until is not None:
            from .meeting_service import MAX_RECURRENCE_OCCURRENCES, count_occurrences_until

            occurrence_count = count_occurrences_until(
                self.scheduled_at,
                timezone_name=self.timezone,
                freq=self.recurrence.freq,
                until=self.recurrence.until,
            )
            if occurrence_count > MAX_RECURRENCE_OCCURRENCES:
                raise ValueError(
                    f"recurrence would generate {occurrence_count} occurrences, "
                    f"exceeding the cap of {MAX_RECURRENCE_OCCURRENCES} - choose an earlier 'until' "
                    "date or use 'count' instead"
                )
        return self


class MeetingConflictCheckRequest(BaseModel):
    scheduled_at: datetime
    duration_minutes: int = Field(default=30, ge=5, le=480)
    exclude_meeting_id: Optional[str] = Field(default=None, max_length=36)


class MeetingUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=300)
    description: Optional[str] = Field(default=None, max_length=4000)
    agenda: Optional[str] = Field(default=None, max_length=4000)
    scheduled_at: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, ge=5, le=480)
    timezone: Optional[str] = Field(default=None, max_length=64)
    attendees: Optional[list[AttendeeEmail]] = Field(default=None, max_length=50)
    # Only meaningful when the target meeting has a non-null recurrence_id;
    # a standalone meeting ignores this (see meeting_service.update_meeting).
    scope: Literal["this", "following"] = "this"


class MeetingNotesUpdateRequest(BaseModel):
    # Post-meeting notes/minutes - unlike every other meeting field, these
    # may be set at any time (see meeting_service.set_meeting_notes), so
    # they get their own dedicated, minimal request body.
    notes: str = Field(default="", max_length=4000)


class MeetingRsvpStatusRequest(BaseModel):
    # Set by the attendee themselves via the public, unauthenticated
    # token-link RSVP page - never "pending", which is only the initial
    # default before anyone has responded.
    status: Literal["accepted", "declined", "tentative"]


class ArticleUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=500)
    content: Optional[str] = None


class ArticleResponse(BaseModel):
    id: str
    title: str
    content: str
    status: str
    template: Optional[str]
    scheduled_publish_at: Optional[datetime] = None
    review_comment: str = ""
    author_id: str
    author_name: str
    author_email: str
    created_at: datetime
    updated_at: datetime


class FileResponse(BaseModel):
    id: str
    original_name: str
    content_type: str
    size_bytes: int
    folder: str
    folder_id: Optional[str] = None
    uploaded_by_id: str
    uploaded_by_name: str
    created_at: datetime


class SearchResult(BaseModel):
    type: Literal["article", "file", "certificate"]
    id: str
    title: str
    snippet: str
    status: Optional[str] = None
    folder: Optional[str] = None
    updated_at: datetime
    relevance: Optional[float] = None


class SearchAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    language: str = "de"
    type: Optional[Literal["article", "file", "certificate"]] = None
    model: Optional[Literal["gpt", "grok"]] = None


class CertificateCreate(BaseModel):
    name: str = Field(max_length=500)
    category: Literal["compliance", "product", "training", "ssl"] = "compliance"
    issuer: str = Field(default="", max_length=500)
    valid_from: date
    valid_to: date
    renewal_in_progress: bool = False
    responsible_name: str = Field(default="", max_length=200)
    responsible_email: str = Field(default="", max_length=200)
    escalate_email: str = Field(default="", max_length=200)
    parent_id: Optional[str] = None
    file_asset_id: Optional[str] = None
    notes: str = ""


class SharePointCertificateImport(BaseModel):
    item_id: str = Field(min_length=1, max_length=200)
    name: Optional[str] = Field(default=None, max_length=500)
    category: Optional[Literal["compliance", "product", "training", "ssl"]] = None
    issuer: str = Field(default="", max_length=500)
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    renewal_in_progress: bool = False
    responsible_name: str = Field(default="", max_length=200)
    responsible_email: str = Field(default="", max_length=200)
    escalate_email: str = Field(default="", max_length=200)
    parent_id: Optional[str] = None
    notes: str = ""


class SharePointFileImport(BaseModel):
    item_id: str = Field(min_length=1, max_length=200)
    folder: str = Field(default="certificates", max_length=200)


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    slug: Optional[str] = Field(default=None, max_length=200)
    short_description: str = Field(default="", max_length=500)
    description: str = ""
    price_cents: int = Field(default=0, ge=0)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    sku: str = Field(default="", max_length=100)
    is_published: bool = False
    sort_order: int = 0
    image_file_asset_id: Optional[str] = None
    stock_qty: int = Field(default=0, ge=0)
    track_inventory: bool = False
    vat_rate_bps: int = Field(default=1900, ge=0, le=10000)


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=500)
    slug: Optional[str] = Field(default=None, max_length=200)
    short_description: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = None
    price_cents: Optional[int] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    sku: Optional[str] = Field(default=None, max_length=100)
    is_published: Optional[bool] = None
    sort_order: Optional[int] = None
    image_file_asset_id: Optional[str] = None
    stock_qty: Optional[int] = Field(default=None, ge=0)
    track_inventory: Optional[bool] = None
    vat_rate_bps: Optional[int] = Field(default=None, ge=0, le=10000)


class ProductResponse(BaseModel):
    id: str
    name: str
    slug: str
    short_description: str
    description: str
    price_cents: int
    currency: str
    sku: str
    is_published: bool
    sort_order: int
    image_file_asset_id: Optional[str] = None
    image_name: Optional[str] = None
    image_url: Optional[str] = None
    stock_qty: int = 0
    track_inventory: bool = False
    vat_rate_bps: int = 1900
    created_by_id: str
    created_by_name: str
    created_at: datetime
    updated_at: datetime


class ShopProductPublic(BaseModel):
    id: str
    name: str
    slug: str
    short_description: str
    description: str
    price_cents: int
    currency: str
    sku: str
    image_url: Optional[str] = None
    sort_order: int
    vat_rate_bps: int = 1900
    track_inventory: bool = False
    stock_available: Optional[int] = None
    in_stock: bool = True


class ShopCheckoutItem(BaseModel):
    product_id: str
    quantity: int = Field(ge=1, le=999)


class ShopCheckoutCustomer(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(default="", max_length=50)
    company: str = Field(default="", max_length=200)
    address_line1: str = Field(min_length=1, max_length=300)
    address_line2: str = Field(default="", max_length=300)
    postal_code: str = Field(min_length=1, max_length=30)
    city: str = Field(min_length=1, max_length=120)
    country: str = Field(default="DE", min_length=2, max_length=2)


class ShopCheckoutRequest(BaseModel):
    items: list[ShopCheckoutItem]
    customer: ShopCheckoutCustomer
    payment_method: Literal["stripe", "invoice"] = "stripe"
    notes: str = ""
    discount_code: str = Field(default="", max_length=50)
    website: str = ""  # honeypot — must stay empty
    turnstile_token: str = ""


class DiscountCodeCreate(BaseModel):
    code: str = Field(min_length=2, max_length=50)
    discount_type: Literal["percent", "fixed"] = "percent"
    percent_off_bps: Optional[int] = Field(default=None, ge=1, le=10000)
    amount_off_cents: Optional[int] = Field(default=None, ge=1)
    min_order_cents: int = Field(default=0, ge=0)
    max_redemptions: Optional[int] = Field(default=None, ge=1)
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None


class DiscountCodeUpdate(BaseModel):
    is_active: Optional[bool] = None
    min_order_cents: Optional[int] = Field(default=None, ge=0)
    max_redemptions: Optional[int] = Field(default=None, ge=1)
    clear_max_redemptions: bool = False
    valid_from: Optional[datetime] = None
    clear_valid_from: bool = False
    valid_until: Optional[datetime] = None
    clear_valid_until: bool = False


class ApplyDiscountRequest(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    subtotal_cents: int = Field(ge=0)
    website: str = ""  # honeypot
    turnstile_token: str = ""


class ShopPageViewRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=500)
    referrer: str = Field(default="", max_length=500)
    session_id: str = Field(..., min_length=8, max_length=64)
    website: str = ""  # honeypot


class CertificateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=500)
    category: Optional[Literal["compliance", "product", "training", "ssl"]] = None
    issuer: Optional[str] = Field(default=None, max_length=500)
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    renewal_in_progress: Optional[bool] = None
    responsible_name: Optional[str] = Field(default=None, max_length=200)
    responsible_email: Optional[str] = Field(default=None, max_length=200)
    escalate_email: Optional[str] = Field(default=None, max_length=200)
    parent_id: Optional[str] = None
    file_asset_id: Optional[str] = None
    notes: Optional[str] = None


class CertificateChildSummary(BaseModel):
    id: str
    name: str
    status: str
    valid_to: date
    days_until_expiry: int


class CertificateResponse(BaseModel):
    id: str
    name: str
    category: str
    issuer: str
    valid_from: date
    valid_to: date
    renewal_in_progress: bool
    renewal_approval_status: str = "none"
    renewal_review_comment: str = ""
    status: str
    days_until_expiry: int
    responsible_name: str
    responsible_email: str
    escalate_email: str = ""
    parent_id: Optional[str] = None
    parent_name: Optional[str] = None
    children: list[CertificateChildSummary] = []
    file_asset_id: Optional[str]
    file_name: Optional[str] = None
    notes: str
    fingerprint: str = ""
    external_source: str = ""
    external_id: str = ""
    created_by_id: str
    created_by_name: str
    created_at: datetime
    updated_at: datetime


class DashboardStats(BaseModel):
    drafts: int
    in_review: int = 0
    scheduled: int = 0
    published: int
    files: int
    certificates: int
    renewals_pending: int = 0
    expiring_30: int = 0
    expiring_60: int = 0
    expiring_90: int = 0
    products: int = 0
    products_published: int = 0
