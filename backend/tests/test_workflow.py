"""
End-to-end workflow smoke test.

Seeds a realistic minimal dataset, then runs each feature in the order an
operator would actually invoke them — verifying that data produced by one
feature flows correctly into the next:

  1. Insights normalization + perf rows (F1)
  2. Adset → audience junction (F1.1)
  3. Cohort LTV snapshots (F3)
  4. LTV forecast on the snapshots (F4)
  5. Creative matrix joining F1 + F1.1 (F5)
  6. Anomaly detection over the perf rows (F6)
  7. Audience funnel using the same junction (F7)
  8. Spend reconciler over Meta + Stripe (F8)
  9. Audience overlap from sync runs (F9)
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from models import LtvCohortSnapshot
from services import (
    anomaly_detector,
    audience_overlap,
    cohort_ltv,
    creative_matrix,
    funnel,
    ltv_forecast,
    spend_reconciler,
)
from tests.factories import (
    make_adset_audience,
    make_contact_ltv,
    make_creative,
    make_matched_conv,
    make_perf,
    make_stripe_txn,
    make_sync_run_with_contacts,
)


def _utc(y, m, d, h=12):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


@pytest.fixture
def seeded(db):
    """
    Two audiences, two creatives, two campaigns, two cohorts of buyers,
    one WoW CPL regression. The numbers are chosen so each downstream
    feature has something non-trivial to compute.
    """
    today = date.today()

    # --- Audiences + adsets + creatives -----------------------------------
    # aud-meta-buyers (high-LTV) → adset-1 + adset-2 (multi-audience-adset later)
    # aud-meta-leads (mid-LTV)  → adset-2 (shared) + adset-3
    make_adset_audience(db, adset_id="adset-1", audience_id="aud-meta-buyers")
    make_adset_audience(db, adset_id="adset-2", audience_id="aud-meta-buyers")
    make_adset_audience(db, adset_id="adset-2", audience_id="aud-meta-leads")
    make_adset_audience(db, adset_id="adset-3", audience_id="aud-meta-leads")

    make_creative(db, creative_id="cr-video", ad_id="ad-1", name="Hero video")
    make_creative(db, creative_id="cr-carousel", ad_id="ad-2", name="Product carousel", format="carousel")
    make_creative(db, creative_id="cr-video-2", ad_id="ad-3", name="Testimonial video")

    # --- Performance: previous 7 days (clean baseline) --------------------
    for i in range(7):
        d = (today - timedelta(days=7 + i)).isoformat()
        make_perf(db, ad_id="ad-1", adset_id="adset-1", date_start=d,
                  spend=20, conversions=2, conversion_value=120,
                  clicks=10, impressions=1000, reach=800)
        make_perf(db, ad_id="ad-2", adset_id="adset-2", date_start=d,
                  spend=15, conversions=1, conversion_value=60,
                  clicks=8, impressions=800, reach=700)
        make_perf(db, ad_id="ad-3", adset_id="adset-3", date_start=d,
                  spend=10, conversions=1, conversion_value=40,
                  clicks=5, impressions=400, reach=350)

    # --- Performance: current 7 days (ad-1 regresses) ---------------------
    # prev: ad-1 = $140 / 14 conv = $10 CPL; ROAS = 840/140 = 6x
    # curr: ad-1 = $140 / 4 conv = $35 CPL (+250%); ROAS = 200/140 = 1.43x (-76%)
    for i in range(7):
        d = (today - timedelta(days=i)).isoformat()
        make_perf(db, ad_id=f"ad-1-{i}", adset_id="adset-1", date_start=d,
                  spend=20, conversions=0 if i < 4 else 1,
                  conversion_value=0 if i < 4 else 50,
                  clicks=10, impressions=1000, reach=800)
        make_perf(db, ad_id=f"ad-2-{i}", adset_id="adset-2", date_start=d,
                  spend=15, conversions=1, conversion_value=65,
                  clicks=8, impressions=800, reach=700)
        make_perf(db, ad_id=f"ad-3-{i}", adset_id="adset-3", date_start=d,
                  spend=10, conversions=1, conversion_value=40,
                  clicks=5, impressions=400, reach=350)

    # --- Buyers + cohorts -------------------------------------------------
    # Two mature meta cohorts (2024-Q1) for forecast comparison + one current
    cohort_a_ts = _utc(2024, 1, 15)  # > 365d ago → fully mature
    cohort_b_ts = _utc(2024, 2, 15)
    # Current cohort = 30 days ago → mature at day-7 (forecastable), not at day-90
    current_ts = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc) - timedelta(days=30)

    # Mature cohort A: 4 buyers, day-7 LTV ~$30, day-90 LTV ~$120 (4x ratio)
    for i in range(4):
        cid = f"a-{i}"
        make_contact_ltv(db, ghl_contact_id=cid, first_purchase_at=cohort_a_ts,
                         transaction_count=2 if i < 2 else 1, net_revenue=120)
        make_matched_conv(db, stripe_session_id=f"sa-{i}", ghl_contact_id=cid,
                          utm_source="meta", stripe_created_at=cohort_a_ts)
        make_stripe_txn(db, stripe_payment_id=f"tx-a-{i}-1", ghl_contact_id=cid,
                        amount_cents=3000, stripe_created_at=cohort_a_ts)
        if i < 2:
            # repeat purchase at day 60
            make_stripe_txn(db, stripe_payment_id=f"tx-a-{i}-2", ghl_contact_id=cid,
                            amount_cents=9000,
                            stripe_created_at=cohort_a_ts + timedelta(days=60))

    # Mature cohort B: similar shape, slightly different LTV (5x ratio)
    for i in range(4):
        cid = f"b-{i}"
        make_contact_ltv(db, ghl_contact_id=cid, first_purchase_at=cohort_b_ts,
                         transaction_count=2 if i < 2 else 1, net_revenue=150)
        make_matched_conv(db, stripe_session_id=f"sb-{i}", ghl_contact_id=cid,
                          utm_source="meta", stripe_created_at=cohort_b_ts)
        make_stripe_txn(db, stripe_payment_id=f"tx-b-{i}-1", ghl_contact_id=cid,
                        amount_cents=3000, stripe_created_at=cohort_b_ts)
        if i < 2:
            make_stripe_txn(db, stripe_payment_id=f"tx-b-{i}-2", ghl_contact_id=cid,
                            amount_cents=12000,
                            stripe_created_at=cohort_b_ts + timedelta(days=60))

    # Current cohort: 2 buyers, day-7 LTV ~$30 (no horizon data yet)
    for i in range(2):
        cid = f"c-{i}"
        make_contact_ltv(db, ghl_contact_id=cid, first_purchase_at=current_ts,
                         transaction_count=1, net_revenue=30)
        make_matched_conv(db, stripe_session_id=f"sc-{i}", ghl_contact_id=cid,
                          utm_source="meta", stripe_created_at=current_ts)
        make_stripe_txn(db, stripe_payment_id=f"tx-c-{i}", ghl_contact_id=cid,
                        amount_cents=3000, stripe_created_at=current_ts)

    # One unmatched stripe txn in the recent reconciler window
    recent_ts = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc) - timedelta(days=3)
    make_stripe_txn(db, stripe_payment_id="tx-unmatched", ghl_contact_id=None,
                    amount_cents=5000, stripe_created_at=recent_ts)

    # --- Sync runs (for overlap) ------------------------------------------
    make_sync_run_with_contacts(db, meta_audience_id="aud-meta-buyers",
                                ghl_contact_ids=[f"a-{i}" for i in range(4)] + ["b-0", "b-1"])
    make_sync_run_with_contacts(db, meta_audience_id="aud-meta-leads",
                                ghl_contact_ids=["b-2", "b-3", "c-0", "c-1"])

    # Cohort keys we'll reference later
    return {
        "cohort_a_key": f"{cohort_a_ts.strftime('%Y-%m')}|meta",
        "cohort_b_key": f"{cohort_b_ts.strftime('%Y-%m')}|meta",
        "cohort_curr_key": f"{current_ts.strftime('%Y-%m')}|meta",
        "today": today,
    }


def test_step_1_perf_rows_present(db, seeded):
    """F1 → perf rows exist for all three ads × 14 days."""
    from models import CampaignPerformance
    rows = db.query(CampaignPerformance).all()
    assert len(rows) >= 14 * 3  # at least one row per (ad, day)


def test_step_2_adset_audience_junction(db, seeded):
    """F1.1 → adset-2 maps to BOTH buyers and leads (multi-audience)."""
    from models import AdsetAudience
    rows = db.query(AdsetAudience).filter_by(adset_id="adset-2").all()
    aud_ids = sorted(r.audience_id for r in rows)
    assert aud_ids == ["aud-meta-buyers", "aud-meta-leads"]


def test_step_3_cohort_snapshots_written(db, seeded):
    """F3 → snapshotting persists curves; mature cohorts have day-365 data."""
    cohort_ltv.snapshot_all(db)
    snaps = db.query(LtvCohortSnapshot).filter_by(cohort_key=seeded["cohort_a_key"]).all()
    offsets = {s.day_offset: s for s in snaps}
    assert set(offsets.keys()) == {0, 7, 30, 60, 90, 180, 365}
    # Day-365 should have all 4 mature; day-7 should also (cohort is years old)
    assert offsets[365].cum_buyers == 4
    # Day-0 LTV per acquired = $30 (first txn) for all 4 = $30
    assert float(offsets[0].ltv_per_acquired) == 30.0
    # Day-60+ should reflect the $90/$120 repeat purchases on 2 members
    # Cohort revenue at 60d = 4×$30 + 2×$90 = $300 → LTV = $75
    assert float(offsets[60].ltv_per_acquired) == 75.0


def test_step_4_forecast_uses_mature_cohorts(db, seeded):
    """F4 → current cohort gets a scaled_baseline forecast from A+B."""
    cohort_ltv.snapshot_all(db)
    result = ltv_forecast.project_ltv(seeded["cohort_curr_key"], 90, db, anchor_days=7)
    # Should NOT be "observed" — current cohort hasn't matured
    # Should NOT be "insufficient_data" — we have two mature meta cohorts
    assert result["method"] == "scaled_baseline", f"got {result}"
    assert result["projected_ltv"] is not None
    assert result["projected_ltv"] > 0


def test_step_5_creative_matrix_joins_via_adset_audience(db, seeded):
    """F5 → cells should show cr-carousel (ad-2 in adset-2) under BOTH audiences."""
    today = seeded["today"]
    out = creative_matrix.build_matrix(
        db, "test-acct",
        (today - timedelta(days=14)).isoformat(),
        today.isoformat(),
    )
    # cr-video (ad-1 in adset-1) → only aud-meta-buyers
    assert "aud-meta-buyers" in out["cells"]["cr-video"]
    assert "aud-meta-leads" not in out["cells"]["cr-video"]
    # cr-carousel (ad-2 in adset-2) → BOTH audiences (multi-audience adset)
    assert "aud-meta-buyers" in out["cells"]["cr-carousel"]
    assert "aud-meta-leads" in out["cells"]["cr-carousel"]
    # Caveat should flag adset-2
    assert "adset-2" in out["caveats"]["multi_audience_adsets"]


def test_step_6_anomaly_catches_seeded_regression(db, seeded):
    """F6 → ad-1's CPL spike and ROAS drop should be detected."""
    result = anomaly_detector.detect_anomalies("test-acct", db, window_days=7)
    rules = {a["rule"] for a in result["anomalies"]}
    # Either CPL spike OR ROAS drop should fire on adset-1
    adset1_alerts = [a for a in result["anomalies"] if a["entity_id"] == "adset-1"]
    assert adset1_alerts, "Expected at least one alert on regressed adset-1"
    assert any(a["rule"] in {"cpl_spike", "roas_drop"} for a in adset1_alerts)


def test_step_7_audience_funnel_chains_correctly(db, seeded):
    """F7 → impressions ≥ clicks ≥ conversions for the audience."""
    today = seeded["today"]
    out = funnel.audience_funnel(
        "aud-meta-buyers",
        (today - timedelta(days=14)).isoformat(),
        today.isoformat(),
        db,
    )
    stages = {s["name"]: s["value"] for s in out["stages"]}
    assert stages["impressions"] > 0
    assert stages["impressions"] >= stages["clicks"]
    assert stages["clicks"] >= stages["meta_conversions"]


def test_step_8_reconciler_shows_unmatched_signal(db, seeded):
    """F8 → unmatched stripe txns should be surfaced (not silently dropped)."""
    today = seeded["today"]
    out = spend_reconciler.reconcile(
        None,
        (today - timedelta(days=14)).isoformat(),
        today.isoformat(),
        db,
    )
    assert out["meta_spend"] > 0
    assert out["stripe_unmatched_txns"] >= 1
    assert out["stripe_unmatched_revenue"] >= 50.0


def test_step_9_overlap_detects_shared_b_members(db, seeded):
    """F9 → aud-meta-buyers and aud-meta-leads share b-0/b-1 vs b-2/b-3 → no overlap."""
    out = audience_overlap.pairwise_overlap(None, db)
    pairs = out["pairs"]
    assert len(pairs) == 1
    p = pairs[0]
    # Buyers: a-0..3, b-0, b-1 (6); Leads: b-2, b-3, c-0, c-1 (4); intersection 0
    assert p["intersection"] == 0
    assert p["union"] == 10
    assert p["jaccard"] == 0.0


def test_workflow_end_to_end_idempotent(db, seeded):
    """Re-running snapshot_all should produce the same snapshot counts."""
    cohort_ltv.snapshot_all(db)
    first_count = db.query(LtvCohortSnapshot).count()
    cohort_ltv.snapshot_all(db)
    second_count = db.query(LtvCohortSnapshot).count()
    assert first_count == second_count, "snapshot_all is not idempotent"
