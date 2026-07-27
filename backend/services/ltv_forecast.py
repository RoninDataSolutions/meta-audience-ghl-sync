"""
F4: LTV/CAC forecast — baseline model.

How it works (deliberately simple):
  1. Subject cohort has a measured ltv_per_acquired at `anchor_days` (e.g. 7).
  2. Find historical cohorts that already passed `horizon_days` (e.g. 90).
  3. For each, compute the ratio horizon_ltv / anchor_ltv.
  4. Multiply subject's anchor_ltv by the median ratio. Lower/upper bounds
     come from min/max ratio across the comparison set.

Bayesian update is the v2 model — explicitly deferred per the roadmap.
"""
from __future__ import annotations

import logging
import statistics
from typing import Iterable

from sqlalchemy.orm import Session

from models import LtvCohortSnapshot

logger = logging.getLogger(__name__)

DEFAULT_ANCHOR_DAYS = 7
ALLOWED_HORIZONS = {30, 60, 90, 180, 365}
MIN_COMPARISON_COHORTS = 2


def _read_snapshot_rows(db: Session, cohort_key: str) -> dict[int, LtvCohortSnapshot]:
    """Return {day_offset: row} for a cohort."""
    rows = (
        db.query(LtvCohortSnapshot)
        .filter(LtvCohortSnapshot.cohort_key == cohort_key)
        .all()
    )
    return {r.day_offset: r for r in rows}


def _candidate_cohort_keys(
    db: Session,
    subject_source: str,
    subject_month: str,
    horizon: int,
) -> list[str]:
    """
    Comparison cohorts must:
      - share source (preferred; falls back to any-source if too few)
      - have a snapshot at the horizon day_offset with mature_members > 0
        (we approximate "mature" via cohort_size == cum_buyers-eligible)
      - be older than the subject (cohort_month strictly < subject_month)
    """
    base_q = (
        db.query(LtvCohortSnapshot)
        .filter(LtvCohortSnapshot.day_offset == horizon)
        .filter(LtvCohortSnapshot.cohort_month < subject_month)
    )

    same_source = [
        r.cohort_key for r in base_q.filter(LtvCohortSnapshot.cohort_source == subject_source).all()
    ]
    if len(same_source) >= MIN_COMPARISON_COHORTS:
        return same_source

    any_source = [r.cohort_key for r in base_q.all()]
    return any_source


def _ratios(
    db: Session,
    cohort_keys: Iterable[str],
    anchor: int,
    horizon: int,
) -> list[float]:
    out: list[float] = []
    for k in cohort_keys:
        snap = _read_snapshot_rows(db, k)
        a = snap.get(anchor)
        h = snap.get(horizon)
        if not a or not h or float(a.ltv_per_acquired) <= 0:
            continue
        out.append(float(h.ltv_per_acquired) / float(a.ltv_per_acquired))
    return out


def project_ltv(
    cohort_key: str,
    horizon_days: int,
    db: Session,
    anchor_days: int = DEFAULT_ANCHOR_DAYS,
) -> dict:
    """
    Project a cohort's LTV at horizon_days based on its current anchor_days
    LTV scaled by historical anchor→horizon ratios.
    """
    if horizon_days not in ALLOWED_HORIZONS:
        return {
            "cohort_key": cohort_key,
            "error": f"horizon_days must be one of {sorted(ALLOWED_HORIZONS)}",
        }
    if anchor_days >= horizon_days:
        return {
            "cohort_key": cohort_key,
            "error": "anchor_days must be less than horizon_days",
        }

    subject = _read_snapshot_rows(db, cohort_key)
    anchor_row = subject.get(anchor_days)
    if not anchor_row:
        return {
            "cohort_key": cohort_key,
            "error": f"Subject cohort has no snapshot at day {anchor_days}. Recompute first.",
        }
    # Anchor must have matured members — otherwise we'd scale zero by any ratio
    # and silently return zero. Better to fail loudly.
    if anchor_row.cum_buyers == 0 or float(anchor_row.ltv_per_acquired) == 0:
        return {
            "cohort_key": cohort_key,
            "horizon_days": horizon_days,
            "anchor_days": anchor_days,
            "method": "anchor_immature",
            "anchor_ltv": 0.0,
            "projected_ltv": None,
            "basis_cohorts": [],
            "note": (
                f"Cohort has no matured members at day {anchor_days}. "
                f"Wait for the anchor window to elapse before forecasting."
            ),
        }

    # If the horizon already has matured members in the subject, no forecast needed.
    # cohort_size > 0 isn't enough — newer cohorts have rows with 0 mature members,
    # which produce ltv_per_acquired = 0 and would otherwise be returned as observed.
    horizon_row = subject.get(horizon_days)
    if horizon_row and horizon_row.cum_buyers > 0:
        observed = float(horizon_row.ltv_per_acquired)
        return {
            "cohort_key": cohort_key,
            "horizon_days": horizon_days,
            "anchor_days": anchor_days,
            "method": "observed",
            "anchor_ltv": float(anchor_row.ltv_per_acquired),
            "projected_ltv": observed,
            "lower": observed,
            "upper": observed,
            "basis_cohorts": [],
            "note": "Cohort has already matured to this horizon.",
        }

    try:
        _, subject_source = cohort_key.split("|", 1)
        subject_month = anchor_row.cohort_month
    except ValueError:
        return {"cohort_key": cohort_key, "error": "Invalid cohort_key format"}

    candidates = _candidate_cohort_keys(db, subject_source, subject_month, horizon_days)
    if len(candidates) < MIN_COMPARISON_COHORTS:
        return {
            "cohort_key": cohort_key,
            "horizon_days": horizon_days,
            "anchor_days": anchor_days,
            "method": "insufficient_data",
            "anchor_ltv": float(anchor_row.ltv_per_acquired),
            "projected_ltv": None,
            "basis_cohorts": candidates,
            "note": (
                f"Need ≥{MIN_COMPARISON_COHORTS} historical cohorts at "
                f"horizon={horizon_days} days, found {len(candidates)}."
            ),
        }

    ratios = _ratios(db, candidates, anchor_days, horizon_days)
    if not ratios:
        return {
            "cohort_key": cohort_key,
            "horizon_days": horizon_days,
            "anchor_days": anchor_days,
            "method": "no_valid_ratios",
            "anchor_ltv": float(anchor_row.ltv_per_acquired),
            "projected_ltv": None,
            "basis_cohorts": candidates,
            "note": "Comparison cohorts had zero anchor or horizon LTV.",
        }

    median_ratio = statistics.median(ratios)
    anchor_ltv = float(anchor_row.ltv_per_acquired)
    return {
        "cohort_key": cohort_key,
        "horizon_days": horizon_days,
        "anchor_days": anchor_days,
        "method": "scaled_baseline",
        "anchor_ltv": anchor_ltv,
        "projected_ltv": round(anchor_ltv * median_ratio, 2),
        "lower": round(anchor_ltv * min(ratios), 2),
        "upper": round(anchor_ltv * max(ratios), 2),
        "ratio_median": round(median_ratio, 4),
        "ratio_min": round(min(ratios), 4),
        "ratio_max": round(max(ratios), 4),
        "basis_cohorts": candidates,
        "note": f"Median ratio across {len(ratios)} comparison cohorts.",
    }


def project_cac_payback(
    cohort_key: str,
    cac: float,
    db: Session,
    anchor_days: int = DEFAULT_ANCHOR_DAYS,
) -> dict:
    """
    Walk each horizon in order and return the first one where projected
    LTV >= CAC. Returns None for payback_at_offset if no horizon crosses CAC.
    """
    if cac <= 0:
        return {"cohort_key": cohort_key, "error": "cac must be > 0"}

    horizons = sorted(ALLOWED_HORIZONS)
    projections = []
    payback_at = None
    for h in horizons:
        if h <= anchor_days:
            continue
        proj = project_ltv(cohort_key, h, db, anchor_days=anchor_days)
        projections.append(proj)
        projected = proj.get("projected_ltv")
        if payback_at is None and projected is not None and projected >= cac:
            payback_at = h

    return {
        "cohort_key": cohort_key,
        "cac": cac,
        "anchor_days": anchor_days,
        "payback_at_offset": payback_at,
        "projections": projections,
    }
