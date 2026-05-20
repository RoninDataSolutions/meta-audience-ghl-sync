"""F4: LTV forecast — DB-backed. Uses snapshots written directly."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from models import LtvCohortSnapshot
from services import ltv_forecast


def _snap(db, key, month, source, offset, ltv, size=10):
    db.add(LtvCohortSnapshot(
        cohort_key=key,
        cohort_month=month,
        cohort_source=source,
        cohort_size=size,
        day_offset=offset,
        cum_revenue=Decimal(str(ltv * size)),
        cum_buyers=size,
        repeat_buyers=size // 2,
        ltv_per_acquired=Decimal(str(ltv)),
    ))
    db.commit()


def test_observed_when_horizon_already_matured(db):
    # Subject cohort already has day-90 snapshot — no forecast needed
    _snap(db, "2025-01|meta", "2025-01", "meta", 7, 10)
    _snap(db, "2025-01|meta", "2025-01", "meta", 90, 50)

    result = ltv_forecast.project_ltv("2025-01|meta", 90, db)
    assert result["method"] == "observed"
    assert result["projected_ltv"] == 50.0


def test_insufficient_data_returns_explicit_error(db):
    _snap(db, "2025-04|meta", "2025-04", "meta", 7, 12)
    result = ltv_forecast.project_ltv("2025-04|meta", 90, db)
    assert result["method"] == "insufficient_data"
    assert result["projected_ltv"] is None


def test_scaled_baseline_uses_median_ratio_of_same_source(db):
    # Two prior same-source cohorts at day 7 + day 90
    # Ratios: 50/10=5x and 60/10=6x → median 5.5
    _snap(db, "2025-01|meta", "2025-01", "meta", 7, 10)
    _snap(db, "2025-01|meta", "2025-01", "meta", 90, 50)
    _snap(db, "2025-02|meta", "2025-02", "meta", 7, 10)
    _snap(db, "2025-02|meta", "2025-02", "meta", 90, 60)

    # Subject only has day 7 data → forecast day 90
    _snap(db, "2025-05|meta", "2025-05", "meta", 7, 20)

    result = ltv_forecast.project_ltv("2025-05|meta", 90, db)
    assert result["method"] == "scaled_baseline"
    # 20 * median(5, 6) = 20 * 5.5 = 110
    assert result["projected_ltv"] == 110.0
    assert result["lower"] == 100.0
    assert result["upper"] == 120.0


def test_falls_back_to_any_source_when_same_source_too_thin(db):
    _snap(db, "2025-01|google", "2025-01", "google", 7, 10)
    _snap(db, "2025-01|google", "2025-01", "google", 90, 30)
    _snap(db, "2025-02|tiktok", "2025-02", "tiktok", 7, 10)
    _snap(db, "2025-02|tiktok", "2025-02", "tiktok", 90, 40)

    _snap(db, "2025-06|meta", "2025-06", "meta", 7, 20)
    result = ltv_forecast.project_ltv("2025-06|meta", 90, db)
    assert result["method"] == "scaled_baseline"
    # ratios 3x, 4x → median 3.5; projected 20 * 3.5 = 70
    assert result["projected_ltv"] == 70.0


def test_cac_payback_returns_first_horizon_above_cac(db):
    _snap(db, "2025-01|meta", "2025-01", "meta", 7, 10)
    _snap(db, "2025-01|meta", "2025-01", "meta", 30, 25)
    _snap(db, "2025-01|meta", "2025-01", "meta", 90, 60)
    _snap(db, "2025-02|meta", "2025-02", "meta", 7, 10)
    _snap(db, "2025-02|meta", "2025-02", "meta", 30, 30)
    _snap(db, "2025-02|meta", "2025-02", "meta", 90, 65)
    _snap(db, "2025-05|meta", "2025-05", "meta", 7, 20)

    result = ltv_forecast.project_cac_payback("2025-05|meta", cac=50, db=db)
    # Day-30: 20 * median(2.5, 3) = 55 → first crossing
    # Day-90: 20 * median(6, 6.5) = 125
    assert result["payback_at_offset"] == 30
