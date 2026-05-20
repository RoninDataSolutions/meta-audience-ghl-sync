"""F7: funnel views."""
from datetime import datetime, timedelta, timezone

import pytest

from services.funnel import account_funnel, audience_funnel
from tests.factories import (
    make_adset_audience,
    make_contact_ltv,
    make_perf,
    make_stripe_txn,
)


def test_audience_funnel_aggregates_across_adsets(db):
    make_adset_audience(db, adset_id="as-1", audience_id="aud-A")
    make_adset_audience(db, adset_id="as-2", audience_id="aud-A")

    make_perf(db, ad_id="ad-1", adset_id="as-1", date_start="2026-05-10",
              spend=100, clicks=20, impressions=1000, conversions=5, conversion_value=500)
    make_perf(db, ad_id="ad-2", adset_id="as-2", date_start="2026-05-10",
              spend=50, clicks=10, impressions=500, conversions=2, conversion_value=200)
    # Excluded adset shouldn't pollute the funnel
    make_adset_audience(db, adset_id="as-3", audience_id="aud-A", relation="excluded")
    make_perf(db, ad_id="ad-3", adset_id="as-3", date_start="2026-05-10",
              spend=999, clicks=999, impressions=99_999, conversions=99, conversion_value=99_999)

    out = audience_funnel("aud-A", "2026-05-01", "2026-05-31", db)
    stages = {s["name"]: s for s in out["stages"]}
    assert stages["impressions"]["value"] == 1500
    assert stages["clicks"]["value"] == 30
    assert stages["meta_conversions"]["value"] == 7
    assert stages["meta_conversions"]["value_dollars"] == 700.0
    # excluded adset NOT in the list
    assert "as-3" not in out["adsets"]


def test_account_funnel_chains_meta_and_stripe(db):
    make_perf(db, ad_id="ad-1", adset_id="as-1", date_start="2026-05-10",
              spend=200, clicks=40, impressions=2000, conversions=10, conversion_value=1000)

    base_ts = datetime(2026, 5, 12, 12, tzinfo=timezone.utc)
    # 3 matched (contributing to matched_stripe_buyers, one becomes repeat)
    for i in range(3):
        cid = f"c-{i}"
        make_stripe_txn(
            db, stripe_payment_id=f"pi-{i}", ghl_contact_id=cid,
            amount_cents=10_000, stripe_created_at=base_ts,
        )
        # c-2 will be repeat
        tx_count = 2 if i == 2 else 1
        make_contact_ltv(
            db, ghl_contact_id=cid, first_purchase_at=base_ts,
            transaction_count=tx_count,
        )
    # 1 unmatched (should not contribute to matched count)
    make_stripe_txn(
        db, stripe_payment_id="pi-unmatched", ghl_contact_id=None,
        amount_cents=5000, stripe_created_at=base_ts,
    )

    out = account_funnel(None, "2026-05-01", "2026-05-31", db)
    stages = {s["name"]: s for s in out["stages"]}
    assert stages["impressions"]["value"] == 2000
    assert stages["matched_stripe_buyers"]["value"] == 3
    assert stages["repeat_buyers"]["value"] == 1
