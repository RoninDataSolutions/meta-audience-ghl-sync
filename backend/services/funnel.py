"""
F7: Funnel viewer per audience and per account.

The honest truth: we don't yet have a canonical local store of GHL contacts
with `first_seen` timestamps, so a true "Meta impression → GHL lead → SQL →
buyer" funnel isn't possible. We surface what we *can* measure:

Audience funnel (Meta-reported, from CampaignPerformance via AdsetAudience):
    impressions → clicks → meta_conversions ($value)

Account funnel (cross-system aggregate, no audience attribution):
    impressions → clicks → meta_conversions → matched_stripe_buyers → repeat_buyers
    where:
      - matched_stripe_buyers = StripeTransaction rows with ghl_contact_id set,
        succeeded, in window
      - repeat_buyers = ContactLtv.transaction_count ≥ 2 among matched buyers

Anything we'd be guessing at (lead time, SQL stage) is omitted rather than
faked. Add it when we persist GHL contacts locally.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import (
    AdsetAudience,
    CampaignPerformance,
    ContactLtv,
    StripeTransaction,
)

logger = logging.getLogger(__name__)


def _aggregate_perf(
    db: Session,
    account_id: str | None,
    adset_ids: list[str] | None,
    since: str,
    until: str,
) -> dict:
    q = (
        db.query(
            func.sum(CampaignPerformance.impressions).label("impressions"),
            func.sum(CampaignPerformance.clicks).label("clicks"),
            func.sum(CampaignPerformance.conversions).label("conversions"),
            func.sum(CampaignPerformance.conversion_value).label("conversion_value"),
            func.sum(CampaignPerformance.spend).label("spend"),
        )
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= since)
        .filter(CampaignPerformance.date_start <= until)
    )
    if account_id:
        q = q.filter(CampaignPerformance.account_id == account_id)
    if adset_ids is not None:
        q = q.filter(CampaignPerformance.adset_id.in_(adset_ids))
    row = q.one()
    return {
        "spend": float(row.spend or 0),
        "impressions": int(row.impressions or 0),
        "clicks": int(row.clicks or 0),
        "conversions": int(row.conversions or 0),
        "conversion_value": float(row.conversion_value or 0),
    }


def audience_funnel(
    audience_id: str,
    since: str,
    until: str,
    db: Session,
    account_id: str | None = None,
) -> dict[str, Any]:
    """
    Meta-only funnel for one audience: sums across every adset that includes
    it (relation='included'). Same double-counting caveat as F1.1.
    """
    aa_q = (
        db.query(AdsetAudience.adset_id)
        .filter(AdsetAudience.audience_id == audience_id)
        .filter(AdsetAudience.relation == "included")
    )
    if account_id:
        aa_q = aa_q.filter(AdsetAudience.account_id == account_id)
    adset_ids = [a.adset_id for a in aa_q.all()]

    if not adset_ids:
        return {
            "audience_id": audience_id,
            "since": since,
            "until": until,
            "adsets": [],
            "stages": [],
            "note": "No adsets currently target this audience.",
        }

    perf = _aggregate_perf(db, account_id, adset_ids, since, until)
    impressions = perf["impressions"]
    clicks = perf["clicks"]
    conversions = perf["conversions"]

    stages = [
        {"name": "impressions", "value": impressions, "rate_from_prev": None},
        {
            "name": "clicks",
            "value": clicks,
            "rate_from_prev": (clicks / impressions) if impressions else None,
        },
        {
            "name": "meta_conversions",
            "value": conversions,
            "value_dollars": perf["conversion_value"],
            "rate_from_prev": (conversions / clicks) if clicks else None,
        },
    ]
    return {
        "audience_id": audience_id,
        "since": since,
        "until": until,
        "adsets": adset_ids,
        "spend": perf["spend"],
        "stages": stages,
        "source": "meta_only",
    }


def _parse_dt(d: str) -> datetime:
    return datetime.fromisoformat(d).replace(tzinfo=timezone.utc)


def account_funnel(
    account_id: str | None,
    since: str,
    until: str,
    db: Session,
) -> dict[str, Any]:
    """
    Account-wide funnel joining Meta (impressions→clicks→conversions) with
    Stripe (matched buyers → repeat buyers). NOT audience-attributed.
    """
    perf = _aggregate_perf(db, account_id, None, since, until)

    since_dt = _parse_dt(since)
    until_dt = _parse_dt(until)

    buyer_q = (
        db.query(StripeTransaction.ghl_contact_id)
        .filter(StripeTransaction.status == "succeeded")
        .filter(StripeTransaction.ghl_contact_id.isnot(None))
        .filter(StripeTransaction.stripe_created_at >= since_dt)
        .filter(StripeTransaction.stripe_created_at <= until_dt)
        .distinct()
    )
    matched_buyer_ids = [r.ghl_contact_id for r in buyer_q.all()]
    matched_buyers = len(matched_buyer_ids)

    repeat_buyers = 0
    if matched_buyer_ids:
        repeat_buyers = (
            db.query(func.count(ContactLtv.id))
            .filter(ContactLtv.ghl_contact_id.in_(matched_buyer_ids))
            .filter(ContactLtv.transaction_count >= 2)
            .scalar()
            or 0
        )

    impressions = perf["impressions"]
    clicks = perf["clicks"]
    meta_conv = perf["conversions"]

    stages = [
        {"name": "impressions", "value": impressions, "rate_from_prev": None},
        {
            "name": "clicks",
            "value": clicks,
            "rate_from_prev": (clicks / impressions) if impressions else None,
        },
        {
            "name": "meta_conversions",
            "value": meta_conv,
            "value_dollars": perf["conversion_value"],
            "rate_from_prev": (meta_conv / clicks) if clicks else None,
        },
        {
            "name": "matched_stripe_buyers",
            "value": matched_buyers,
            "rate_from_prev": (matched_buyers / meta_conv) if meta_conv else None,
            "note": "Stripe txns matched to a GHL contact in window. Match rate is a data-quality signal.",
        },
        {
            "name": "repeat_buyers",
            "value": repeat_buyers,
            "rate_from_prev": (repeat_buyers / matched_buyers) if matched_buyers else None,
            "note": "Matched buyers with transaction_count ≥ 2 (lifetime, not in-window).",
        },
    ]
    return {
        "account_id": account_id or "default",
        "since": since,
        "until": until,
        "spend": perf["spend"],
        "stages": stages,
        "source": "meta+stripe (account-level, not audience-attributed)",
    }
