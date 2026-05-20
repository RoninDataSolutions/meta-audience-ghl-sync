"""F8: spend reconciler."""
from datetime import datetime, timezone

import pytest

from services.spend_reconciler import reconcile
from tests.factories import make_perf, make_stripe_txn


def test_meta_overreport_vs_stripe_yields_positive_divergence(db):
    # Meta claims $500 revenue on $100 spend (5x ROAS)
    make_perf(db, ad_id="ad-1", adset_id="as-1", date_start="2026-05-10",
              spend=100, conversion_value=500)
    # Stripe only confirms $300 matched (true ROAS 3x)
    base_ts = datetime(2026, 5, 11, 12, tzinfo=timezone.utc)
    for i in range(3):
        make_stripe_txn(
            db, stripe_payment_id=f"pi-{i}", ghl_contact_id=f"c-{i}",
            amount_cents=10_000, stripe_created_at=base_ts,
        )

    out = reconcile(None, "2026-05-01", "2026-05-31", db)
    assert out["meta_spend"] == 100.0
    assert out["meta_reported_revenue"] == 500.0
    assert out["meta_roas"] == 5.0
    assert out["stripe_matched_revenue"] == 300.0
    assert out["true_roas"] == 3.0
    # divergence = (5 - 3) / 3 ≈ 0.667
    assert out["divergence_pct"] is not None
    assert 0.6 < out["divergence_pct"] < 0.7


def test_unmatched_txns_surfaced_separately(db):
    make_perf(db, ad_id="ad-1", adset_id="as-1", date_start="2026-05-10",
              spend=100, conversion_value=200)

    base_ts = datetime(2026, 5, 11, 12, tzinfo=timezone.utc)
    make_stripe_txn(
        db, stripe_payment_id="pi-matched", ghl_contact_id="c-1",
        amount_cents=10_000, stripe_created_at=base_ts,
    )
    make_stripe_txn(
        db, stripe_payment_id="pi-unmatched", ghl_contact_id=None,
        amount_cents=15_000, stripe_created_at=base_ts,
    )

    out = reconcile(None, "2026-05-01", "2026-05-31", db)
    assert out["stripe_matched_revenue"] == 100.0
    assert out["stripe_unmatched_revenue"] == 150.0
    assert out["stripe_unmatched_txns"] == 1
