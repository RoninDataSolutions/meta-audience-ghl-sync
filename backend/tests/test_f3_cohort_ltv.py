"""F3: cohort LTV — DB-backed."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from services import cohort_ltv
from tests.factories import make_contact_ltv, make_matched_conv, make_stripe_txn


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 12, 0, tzinfo=timezone.utc)


def test_list_cohorts_groups_by_month_and_source(db):
    # Two March meta buyers, one April google buyer
    for i, (contact_id, source, month) in enumerate([
        ("c-meta-1", "meta", 3),
        ("c-meta-2", "meta", 3),
        ("c-google-1", "google", 4),
    ]):
        ts = _utc(2025, month, 5 + i)
        make_contact_ltv(db, ghl_contact_id=contact_id, first_purchase_at=ts)
        make_matched_conv(
            db,
            stripe_session_id=f"ses-{contact_id}",
            ghl_contact_id=contact_id,
            utm_source=source,
            stripe_created_at=ts,
        )

    cohorts = cohort_ltv.list_cohorts(db)
    keys = {c["cohort_key"]: c["size"] for c in cohorts}
    assert keys["2025-03|meta"] == 2
    assert keys["2025-04|google"] == 1


def test_compute_curve_uses_mature_members_only(db):
    """A buyer who joined 2 days ago should NOT be in the day-7 denominator."""
    today = datetime.now(timezone.utc)
    fresh = today - timedelta(days=2)
    mature = today - timedelta(days=60)

    make_contact_ltv(db, ghl_contact_id="c-mature", first_purchase_at=mature, net_revenue=120)
    make_matched_conv(
        db, stripe_session_id="s-mature", ghl_contact_id="c-mature",
        utm_source="meta", stripe_created_at=mature,
    )
    make_stripe_txn(
        db, stripe_payment_id="t-mature", ghl_contact_id="c-mature",
        amount_cents=12000, stripe_created_at=mature,
    )

    make_contact_ltv(db, ghl_contact_id="c-fresh", first_purchase_at=fresh, net_revenue=80)
    make_matched_conv(
        db, stripe_session_id="s-fresh", ghl_contact_id="c-fresh",
        utm_source="meta", stripe_created_at=fresh,
    )
    make_stripe_txn(
        db, stripe_payment_id="t-fresh", ghl_contact_id="c-fresh",
        amount_cents=8000, stripe_created_at=fresh,
    )

    # Build cohort key from mature member's month
    cohort_key = f"{mature.strftime('%Y-%m')}|meta"
    curve = cohort_ltv.compute_ltv_curve(cohort_key, db)
    by_offset = {p["day_offset"]: p for p in curve["points"]}

    # Day 30: only c-mature has matured 30+ days. c-fresh excluded.
    # But cohort_key picks only mature's month, so c-fresh isn't even in this cohort
    # unless they share the same month. Test the inverse: fresh's cohort.
    assert curve["size"] == 1

    fresh_cohort = f"{fresh.strftime('%Y-%m')}|meta"
    fresh_curve = cohort_ltv.compute_ltv_curve(fresh_cohort, db)
    fresh_by_offset = {p["day_offset"]: p for p in fresh_curve["points"]}
    # at day_offset 0 the member is mature; at day_offset 30 they are NOT (only 2 days in)
    assert fresh_by_offset[0]["mature_members"] == 1
    assert fresh_by_offset[30]["mature_members"] == 0
    # day-30 LTV per acquired should be 0 since no one has matured
    assert fresh_by_offset[30]["ltv_per_acquired"] == 0


def test_snapshot_persists_each_offset(db):
    from models import LtvCohortSnapshot

    ts = _utc(2024, 1, 15)
    make_contact_ltv(db, ghl_contact_id="c-1", first_purchase_at=ts, net_revenue=100)
    make_matched_conv(
        db, stripe_session_id="s-1", ghl_contact_id="c-1",
        utm_source="meta", stripe_created_at=ts,
    )
    make_stripe_txn(
        db, stripe_payment_id="t-1", ghl_contact_id="c-1",
        amount_cents=10000, stripe_created_at=ts,
    )

    cohort_ltv.snapshot_cohort("2024-01|meta", db)
    snaps = db.query(LtvCohortSnapshot).filter_by(cohort_key="2024-01|meta").all()
    offsets = sorted(s.day_offset for s in snaps)
    assert offsets == [0, 7, 30, 60, 90, 180, 365]
