"""
F8: Spend reconciler — true ROAS vs Meta-reported ROAS.

  true_revenue = sum(StripeTransaction.amount_cents - refunded_amount)
                 over matched txns (ghl_contact_id IS NOT NULL, succeeded)
                 in window
  meta_revenue = sum(CampaignPerformance.conversion_value) in window
  meta_spend   = sum(CampaignPerformance.spend) in window

  true_roas = true_revenue / meta_spend
  meta_roas = meta_revenue / meta_spend
  divergence_pct = (meta_roas - true_roas) / true_roas

Meta typically over-counts via view-through + last-click; we expect
meta_roas > true_roas. Surfacing the gap is the value.

Audience-level reconciliation is intentionally out of scope — Stripe
revenue can't be attributed back to a specific audience without an
identity-level fbclid/utm join that we don't yet do reliably.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import CampaignPerformance, StripeTransaction

logger = logging.getLogger(__name__)


def _meta_window(db: Session, account_id: str | None, since: str, until: str) -> dict:
    q = (
        db.query(
            func.sum(CampaignPerformance.spend).label("spend"),
            func.sum(CampaignPerformance.conversion_value).label("conv_value"),
            func.sum(CampaignPerformance.conversions).label("conversions"),
        )
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= since)
        .filter(CampaignPerformance.date_start <= until)
    )
    if account_id:
        q = q.filter(CampaignPerformance.account_id == account_id)
    row = q.one()
    return {
        "spend": float(row.spend or 0),
        "conv_value": float(row.conv_value or 0),
        "conversions": int(row.conversions or 0),
    }


def _stripe_window(db: Session, since: str, until: str) -> dict:
    since_dt = datetime.fromisoformat(since).replace(tzinfo=timezone.utc)
    until_dt = datetime.fromisoformat(until).replace(tzinfo=timezone.utc)
    rows = (
        db.query(StripeTransaction)
        .filter(StripeTransaction.status == "succeeded")
        .filter(StripeTransaction.ghl_contact_id.isnot(None))
        .filter(StripeTransaction.stripe_created_at >= since_dt)
        .filter(StripeTransaction.stripe_created_at <= until_dt)
        .all()
    )
    matched_cents = 0
    matched_count = 0
    unmatched_cents = 0
    unmatched_count = 0
    for t in rows:
        net = (t.amount_cents or 0) - (t.refunded_amount or 0)
        matched_cents += net
        matched_count += 1

    # Unmatched window stat — useful as a data-quality signal.
    unm_rows = (
        db.query(
            func.count(StripeTransaction.id).label("c"),
            func.sum(StripeTransaction.amount_cents).label("amt"),
            func.sum(StripeTransaction.refunded_amount).label("ref"),
        )
        .filter(StripeTransaction.status == "succeeded")
        .filter(StripeTransaction.ghl_contact_id.is_(None))
        .filter(StripeTransaction.stripe_created_at >= since_dt)
        .filter(StripeTransaction.stripe_created_at <= until_dt)
    ).one()
    unmatched_count = int(unm_rows.c or 0)
    unmatched_cents = int((unm_rows.amt or 0) - (unm_rows.ref or 0))

    return {
        "matched_revenue": matched_cents / 100,
        "matched_txns": matched_count,
        "unmatched_revenue": unmatched_cents / 100,
        "unmatched_txns": unmatched_count,
    }


def reconcile(
    account_id: str | None,
    since: str,
    until: str,
    db: Session,
) -> dict:
    meta = _meta_window(db, account_id, since, until)
    stripe = _stripe_window(db, since, until)

    meta_spend = meta["spend"]
    meta_roas = (meta["conv_value"] / meta_spend) if meta_spend > 0 else None
    true_roas = (stripe["matched_revenue"] / meta_spend) if meta_spend > 0 else None

    divergence_pct = None
    if meta_roas is not None and true_roas is not None and true_roas > 0:
        divergence_pct = (meta_roas - true_roas) / true_roas

    return {
        "account_id": account_id or "default",
        "since": since,
        "until": until,
        "meta_spend": round(meta_spend, 2),
        "meta_reported_revenue": round(meta["conv_value"], 2),
        "meta_reported_conversions": meta["conversions"],
        "meta_roas": round(meta_roas, 4) if meta_roas is not None else None,
        "stripe_matched_revenue": round(stripe["matched_revenue"], 2),
        "stripe_matched_txns": stripe["matched_txns"],
        "stripe_unmatched_revenue": round(stripe["unmatched_revenue"], 2),
        "stripe_unmatched_txns": stripe["unmatched_txns"],
        "true_roas": round(true_roas, 4) if true_roas is not None else None,
        "divergence_pct": round(divergence_pct, 4) if divergence_pct is not None else None,
        "note": (
            "Meta typically over-reports via view-through. divergence > 0 means "
            "Meta is claiming more revenue than Stripe can confirm against "
            "matched contacts. divergence < 0 may indicate unmatched txns "
            "(check stripe_unmatched_*)."
        ),
    }
