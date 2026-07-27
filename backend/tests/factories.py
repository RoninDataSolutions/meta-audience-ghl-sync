"""
Seed factories for smoke tests. Kept dumb and explicit — each function
inserts one row and returns the model. Tests compose what they need.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from models import (
    AdCreative,
    AdsetAudience,
    CampaignPerformance,
    ContactLtv,
    MatchedConversion,
    StripeTransaction,
    SyncConfig,
    SyncContact,
    SyncRun,
    SyncStatus,
)


def make_perf(
    db: Session,
    *,
    account_id: str = "test-acct",
    campaign_id: str = "camp-1",
    campaign_name: str = "Campaign 1",
    adset_id: str = "adset-1",
    adset_name: str = "Adset 1",
    ad_id: str = "ad-1",
    ad_name: str = "Ad 1",
    date_start: str,
    spend: float = 100.0,
    impressions: int = 10_000,
    reach: int = 8_000,
    clicks: int = 200,
    conversions: int = 5,
    conversion_value: float = 500.0,
    breakdown_key: str = "",
) -> CampaignPerformance:
    row = CampaignPerformance(
        account_id=account_id,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        adset_id=adset_id,
        adset_name=adset_name,
        ad_id=ad_id,
        ad_name=ad_name,
        date_start=date_start,
        date_stop=date_start,
        breakdown_key=breakdown_key,
        spend=Decimal(str(spend)),
        impressions=impressions,
        reach=reach,
        frequency=Decimal(str(impressions / reach if reach else 0)),
        clicks=clicks,
        ctr=Decimal(str((clicks / impressions) if impressions else 0)),
        cpm=Decimal(str((spend / impressions * 1000) if impressions else 0)),
        cpc=Decimal(str((spend / clicks) if clicks else 0)),
        conversions=conversions,
        conversion_value=Decimal(str(conversion_value)),
        roas=Decimal(str((conversion_value / spend) if spend else 0)),
    )
    db.add(row)
    db.commit()
    return row


def make_creative(
    db: Session,
    *,
    account_id: str = "test-acct",
    creative_id: str,
    ad_id: str,
    name: str = "Test Creative",
    format: str = "video",
) -> AdCreative:
    row = AdCreative(
        account_id=account_id,
        creative_id=creative_id,
        ad_id=ad_id,
        name=name,
        format=format,
        thumbnail_url="https://example.com/thumb.jpg",
        asset_hash=f"hash-{creative_id}",
    )
    db.add(row)
    db.commit()
    return row


def make_adset_audience(
    db: Session,
    *,
    account_id: str = "test-acct",
    adset_id: str,
    audience_id: str,
    relation: str = "included",
) -> AdsetAudience:
    row = AdsetAudience(
        account_id=account_id,
        adset_id=adset_id,
        audience_id=audience_id,
        relation=relation,
    )
    db.add(row)
    db.commit()
    return row


def make_stripe_txn(
    db: Session,
    *,
    stripe_payment_id: str,
    ghl_contact_id: str | None,
    amount_cents: int = 5000,
    stripe_created_at: datetime,
    refunded_amount: int = 0,
    status: str = "succeeded",
) -> StripeTransaction:
    row = StripeTransaction(
        stripe_payment_id=stripe_payment_id,
        customer_email=f"{stripe_payment_id}@example.com",
        amount_cents=amount_cents,
        currency="usd",
        status=status,
        stripe_created_at=stripe_created_at,
        ghl_contact_id=ghl_contact_id,
        match_status="matched" if ghl_contact_id else "pending",
        refunded_amount=refunded_amount,
    )
    db.add(row)
    db.commit()
    return row


def make_contact_ltv(
    db: Session,
    *,
    ghl_contact_id: str,
    first_purchase_at: datetime,
    last_purchase_at: datetime | None = None,
    transaction_count: int = 1,
    net_revenue: float = 50.0,
) -> ContactLtv:
    row = ContactLtv(
        ghl_contact_id=ghl_contact_id,
        ghl_email=f"{ghl_contact_id}@example.com",
        first_purchase_at=first_purchase_at,
        last_purchase_at=last_purchase_at or first_purchase_at,
        transaction_count=transaction_count,
        total_revenue=Decimal(str(net_revenue)),
        net_revenue=Decimal(str(net_revenue)),
    )
    db.add(row)
    db.commit()
    return row


def make_matched_conv(
    db: Session,
    *,
    stripe_session_id: str,
    ghl_contact_id: str,
    utm_source: str,
    amount_cents: int = 5000,
    stripe_created_at: datetime,
) -> MatchedConversion:
    row = MatchedConversion(
        stripe_session_id=stripe_session_id,
        stripe_email=f"{stripe_session_id}@example.com",
        amount_cents=amount_cents,
        stripe_created_at=stripe_created_at,
        ghl_contact_id=ghl_contact_id,
        ghl_email=f"{ghl_contact_id}@example.com",
        ghl_utm_source=utm_source,
        match_method="email",
        match_score=100,
        capi_status="sent",
        source="webhook",
    )
    db.add(row)
    db.commit()
    return row


def make_sync_run_with_contacts(
    db: Session,
    *,
    meta_audience_id: str,
    ghl_contact_ids: list[str],
    matched_count: int | None = None,
) -> SyncRun:
    cfg = SyncConfig(
        ghl_ltv_field_key="contact.ltv",
        ghl_ltv_field_name="LTV",
        meta_ad_account_id="act_123",
        meta_audience_id=meta_audience_id,
    )
    db.add(cfg)
    db.flush()
    run = SyncRun(
        config_id=cfg.id,
        status=SyncStatus.SUCCESS.value,
        meta_audience_id=meta_audience_id,
        meta_audience_name=meta_audience_id,
        contacts_processed=len(ghl_contact_ids),
        contacts_matched=matched_count if matched_count is not None else len(ghl_contact_ids),
        completed_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()
    for cid in ghl_contact_ids:
        db.add(SyncContact(
            sync_run_id=run.id,
            ghl_contact_id=cid,
            meta_matched=True,
        ))
    db.commit()
    return run
