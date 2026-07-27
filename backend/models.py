import enum
from datetime import datetime, timezone

from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Text, Numeric, ForeignKey, JSON,
    BigInteger, LargeBinary, UniqueConstraint,
)
from database import Base


class SyncStatus(str, enum.Enum):
    RUNNING = "running"
    SUCCESS = "success"
    WARNING = "warning"
    FAILED = "failed"


class SyncConfig(Base):
    __tablename__ = "sync_configs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ghl_ltv_field_key = Column(String, nullable=False)
    ghl_ltv_field_name = Column(String, nullable=False)
    meta_ad_account_id = Column(String, nullable=False)
    meta_audience_id = Column(String, nullable=True)
    meta_lookalike_id = Column(String, nullable=True)
    sync_enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    config_id = Column(Integer, ForeignKey("sync_configs.id"), nullable=False)
    started_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime, nullable=True)
    status = Column(String, default=SyncStatus.RUNNING)
    contacts_processed = Column(Integer, default=0)
    contacts_matched = Column(Integer, default=0)
    meta_audience_id = Column(String, nullable=True)
    meta_audience_name = Column(String, nullable=True)
    meta_lookalike_id = Column(String, nullable=True)
    meta_lookalike_name = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    normalization_stats = Column(JSON, nullable=True)


class AdAccount(Base):
    __tablename__ = "ad_accounts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(50), nullable=False, unique=True)
    account_name = Column(String(255), nullable=False)
    meta_access_token = Column(Text, nullable=True)
    notification_email = Column(String(255), nullable=True)
    audit_cron = Column(String(50), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    last_audit_at = Column(DateTime, nullable=True)
    currency = Column(String(10), nullable=True)
    timezone_name = Column(String(100), nullable=True)
    website_url = Column(Text, nullable=True)
    business_profile = Column(JSON, nullable=True, default=dict)
    business_notes = Column(Text, nullable=True)
    aws_secret_name = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))


class AuditReport(Base):
    __tablename__ = "audit_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(50), nullable=False)
    generated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    raw_metrics = Column(JSON, nullable=True)
    analyses = Column(JSON, nullable=False, default=dict)
    total_spend_7d = Column(Numeric(12, 2), nullable=True)
    total_spend_30d = Column(Numeric(12, 2), nullable=True)
    total_conversions_7d = Column(Integer, nullable=True)
    total_conversions_30d = Column(Integer, nullable=True)
    total_impressions_7d = Column(BigInteger, nullable=True)
    total_impressions_30d = Column(BigInteger, nullable=True)
    total_clicks_7d = Column(Integer, nullable=True)
    total_clicks_30d = Column(Integer, nullable=True)
    avg_cpa_30d = Column(Numeric(10, 2), nullable=True)
    avg_ctr_30d = Column(Numeric(6, 3), nullable=True)
    avg_roas_30d = Column(Numeric(10, 2), nullable=True)
    campaign_count = Column(Integer, nullable=True)
    audience_count = Column(Integer, nullable=True)
    pdf_report = Column(LargeBinary, nullable=True)
    pdf_filename = Column(String(255), nullable=True)
    report_notes = Column(Text, nullable=True)
    audit_contexts = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default="in_progress")
    error_message = Column(Text, nullable=True)
    models_used = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class SyncContact(Base):
    __tablename__ = "sync_contacts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sync_run_id = Column(Integer, ForeignKey("sync_runs.id"), nullable=False)
    ghl_contact_id = Column(String, nullable=False)
    email = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    raw_ltv = Column(Numeric, default=0)
    normalized_value = Column(Integer, default=0)
    meta_matched = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


# ── Conversion Tracking ──────────────────────────────────────────────────────


class StripeTransaction(Base):
    __tablename__ = "stripe_transactions"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Stripe identifiers
    stripe_payment_id = Column(String(255), nullable=False, unique=True)
    stripe_customer_id = Column(String(255), nullable=True)
    stripe_session_id = Column(String(255), nullable=True)
    stripe_invoice_id = Column(String(255), nullable=True)

    # Customer info
    customer_email = Column(String(255), nullable=True)
    customer_phone = Column(String(50), nullable=True)
    customer_name = Column(String(255), nullable=True)

    # Payment details
    amount_cents = Column(Integer, nullable=False)
    currency = Column(String(10), nullable=False, default="usd")
    status = Column(String(30), nullable=False)
    payment_method = Column(String(50), nullable=True)
    stripe_created_at = Column(DateTime, nullable=False)

    # Product details (kept locally — NEVER sent to Meta)
    line_items = Column(JSON, nullable=True)
    product_name = Column(String(255), nullable=True)
    product_id = Column(String(255), nullable=True)
    price_id = Column(String(255), nullable=True)
    quantity = Column(Integer, default=1)
    stripe_metadata = Column(JSON, nullable=True)

    # GHL linkage
    ghl_contact_id = Column(String(255), nullable=True)
    match_method = Column(String(30), nullable=True)
    match_status = Column(String(20), default="pending")

    # Refund tracking
    refunded_amount = Column(Integer, default=0)
    refund_date = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))


class ContactLtv(Base):
    __tablename__ = "contact_ltv"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ghl_contact_id = Column(String(255), nullable=False, unique=True)
    ghl_name = Column(String(255), nullable=True)
    ghl_email = Column(String(255), nullable=True)

    total_revenue = Column(Numeric(12, 2), nullable=False, default=0)
    total_refunds = Column(Numeric(12, 2), nullable=False, default=0)
    net_revenue = Column(Numeric(12, 2), nullable=False, default=0)
    transaction_count = Column(Integer, nullable=False, default=0)
    first_purchase_at = Column(DateTime, nullable=True)
    last_purchase_at = Column(DateTime, nullable=True)
    avg_order_value = Column(Numeric(10, 2), nullable=True)

    # Product breakdown (kept locally — NEVER sent to Meta)
    products_purchased = Column(JSON, default=list)

    days_as_customer = Column(Integer, nullable=True)
    purchase_frequency = Column(Numeric(6, 2), nullable=True)

    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))


class MatchedConversion(Base):
    __tablename__ = "matched_conversions"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Stripe side
    stripe_session_id = Column(String(255), nullable=False, unique=True)
    stripe_customer_id = Column(String(255), nullable=True)
    stripe_email = Column(String(255), nullable=True)
    stripe_phone = Column(String(50), nullable=True)
    stripe_name = Column(String(255), nullable=True)
    amount_cents = Column(Integer, nullable=False)
    currency = Column(String(10), nullable=False, default="usd")
    stripe_created_at = Column(DateTime, nullable=False)

    # GHL side
    ghl_contact_id = Column(String(255), nullable=True)
    ghl_email = Column(String(255), nullable=True)
    ghl_phone = Column(String(50), nullable=True)
    ghl_name = Column(String(255), nullable=True)
    ghl_fbclid = Column(Text, nullable=True)
    ghl_fbp = Column(Text, nullable=True)
    ghl_utm_source = Column(String(255), nullable=True)
    ghl_utm_medium = Column(String(255), nullable=True)
    ghl_utm_campaign = Column(String(255), nullable=True)

    # Match metadata
    match_method = Column(String(30), nullable=True)
    match_score = Column(Integer, nullable=True)
    match_candidates = Column(JSON, nullable=True)

    # Meta CAPI status
    capi_status = Column(String(20), nullable=False, default="pending")
    capi_event_id = Column(String(255), nullable=True)
    capi_sent_at = Column(DateTime, nullable=True)
    capi_response = Column(JSON, nullable=True)
    capi_error = Column(Text, nullable=True)

    source = Column(String(20), nullable=False, default="webhook")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class ContactIdentityMap(Base):
    __tablename__ = "contact_identity_map"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stripe_customer_id = Column(String(255), nullable=True)
    stripe_email = Column(String(255), nullable=True)
    ghl_contact_id = Column(String(255), nullable=False)
    match_method = Column(String(30), nullable=False)
    match_score = Column(Integer, nullable=True)
    confirmed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("stripe_customer_id", "ghl_contact_id", name="uq_cim_customer_ghl"),
        UniqueConstraint("stripe_email", "ghl_contact_id", name="uq_cim_email_ghl"),
    )


# ── F1: Meta Insights ingester ──────────────────────────────────────────────


class AdCreative(Base):
    """
    Snapshot of a Meta ad creative. Stored once per (account_id, creative_id);
    re-fetched if name/asset_hash changes. Lets us join performance back to a
    stable creative even when Meta renames the ad.
    """
    __tablename__ = "ad_creatives"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(50), nullable=False, index=True)
    creative_id = Column(String(100), nullable=False)
    ad_id = Column(String(100), nullable=True, index=True)
    name = Column(String(500), nullable=True)
    format = Column(String(20), nullable=True)  # video | carousel | image
    thumbnail_url = Column(Text, nullable=True)
    video_id = Column(String(100), nullable=True)
    primary_text = Column(Text, nullable=True)
    headline = Column(Text, nullable=True)
    asset_hash = Column(String(128), nullable=True, index=True)
    raw = Column(JSON, nullable=True)
    first_seen_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                          onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("account_id", "creative_id", name="uq_creative_account"),
    )


class AdsetAudience(Base):
    """
    Many-to-many junction: which custom/lookalike audiences each adset
    targets. One adset can include several audiences (e.g. tier 1 + tier 3
    lookalikes), so we can't store this on CampaignPerformance directly.
    Refreshed nightly alongside the insights pull.
    """
    __tablename__ = "adset_audiences"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(50), nullable=False, index=True)
    adset_id = Column(String(100), nullable=False, index=True)
    audience_id = Column(String(100), nullable=False, index=True)
    relation = Column(String(20), nullable=False, default="included")  # included | excluded
    last_seen_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                          onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint(
            "account_id", "adset_id", "audience_id", "relation",
            name="uq_adset_audience",
        ),
    )


class CampaignPerformance(Base):
    """
    Per-day performance row from Meta Marketing API /insights.
    Idempotent on (account_id, ad_id, date_start, breakdown_key).
    breakdown_key encodes the breakdown dimensions for this row
    (e.g. "region:CA", "age:25-34|gender:female", or "" for un-broken-down).
    """
    __tablename__ = "campaign_performance"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(50), nullable=False, index=True)
    campaign_id = Column(String(100), nullable=True, index=True)
    campaign_name = Column(String(500), nullable=True)
    adset_id = Column(String(100), nullable=True, index=True)
    adset_name = Column(String(500), nullable=True)
    ad_id = Column(String(100), nullable=True, index=True)
    ad_name = Column(String(500), nullable=True)
    audience_id = Column(String(100), nullable=True, index=True)

    date_start = Column(String(20), nullable=False, index=True)
    date_stop = Column(String(20), nullable=False)
    breakdown_key = Column(String(255), nullable=False, default="")

    spend = Column(Numeric(12, 2), nullable=True)
    impressions = Column(BigInteger, nullable=True)
    reach = Column(BigInteger, nullable=True)
    frequency = Column(Numeric(8, 4), nullable=True)
    clicks = Column(Integer, nullable=True)
    ctr = Column(Numeric(8, 4), nullable=True)
    cpm = Column(Numeric(10, 4), nullable=True)
    cpc = Column(Numeric(10, 4), nullable=True)
    conversions = Column(Integer, nullable=True)
    conversion_value = Column(Numeric(12, 2), nullable=True)
    roas = Column(Numeric(10, 4), nullable=True)

    raw = Column(JSON, nullable=True)
    fetched_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint(
            "account_id", "ad_id", "date_start", "breakdown_key",
            name="uq_perf_ad_day_breakdown",
        ),
    )


# ── F3: Cohort LTV ──────────────────────────────────────────────────────────


class LtvCohortSnapshot(Base):
    """
    A row per (cohort_key, day_offset) pair. cohort_key is "YYYY-MM|source"
    where source is utm_source from MatchedConversion, falling back to
    'unknown'. day_offset ∈ {0, 7, 30, 60, 90, 180, 365}. cohort entry =
    contact's first_purchase_at.
    """
    __tablename__ = "ltv_cohort_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cohort_key = Column(String(100), nullable=False, index=True)
    cohort_month = Column(String(20), nullable=False, index=True)
    cohort_source = Column(String(100), nullable=False, default="unknown")
    cohort_size = Column(Integer, nullable=False)
    day_offset = Column(Integer, nullable=False)
    cum_revenue = Column(Numeric(12, 2), nullable=False, default=0)
    cum_buyers = Column(Integer, nullable=False, default=0)
    repeat_buyers = Column(Integer, nullable=False, default=0)
    ltv_per_acquired = Column(Numeric(12, 4), nullable=False, default=0)
    computed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("cohort_key", "day_offset", name="uq_cohort_day"),
    )


class HeatmapSnapshot(Base):
    """
    A point-in-time snapshot of the Geo ROAS heat map for a given account
    and time window. Stores the full geographic_breakdown payload so we can:
      - Re-render the dashboard without re-fetching from Meta/Stripe/GHL
      - Compare two snapshots later (delta in ROAS by state, etc.)
      - Audit / archive each generation
    """
    __tablename__ = "heatmap_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(50), nullable=False, index=True)
    account_name = Column(String(255), nullable=True)
    generated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    days_back = Column(Integer, nullable=False)
    since = Column(String(20), nullable=True)
    until = Column(String(20), nullable=True)

    # Source of generation: 'api', 'pdf', 'audit'
    source = Column(String(20), nullable=False, default="api")

    # Full geographic_breakdown payload (states + narrative + summary + tier_totals + reallocation)
    geographic_breakdown = Column(JSON, nullable=False)

    # Denormalized summary columns for cheap listing/filtering without unpacking JSON
    total_spend = Column(Numeric(12, 2), nullable=True)
    total_ltv = Column(Numeric(12, 2), nullable=True)
    ltv_roas = Column(Numeric(8, 4), nullable=True)
    projected_revenue_gain = Column(Numeric(12, 2), nullable=True)
    states_with_spend = Column(Integer, nullable=True)
    states_with_paying = Column(Integer, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
