"""
F3: Cohort LTV read endpoints.

GET  /cohorts              → list of available cohorts with size + freshness
GET  /cohorts/{key}        → curve, computed live (slow if cohort is large)
GET  /cohorts/{key}/snapshot → curve from snapshot table (fast)
GET  /cohorts/compare      → ?keys=a,b,c → side-by-side curves from snapshots
POST /cohorts/recompute    → manual trigger of snapshot_all
"""
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import SessionLocal, get_db
from models import LtvCohortSnapshot
from services import cohort_ltv

logger = logging.getLogger(__name__)
router = APIRouter()


def _snapshot_to_point(s: LtvCohortSnapshot) -> dict[str, Any]:
    return {
        "day_offset": s.day_offset,
        "cohort_size": s.cohort_size,
        "cum_revenue": float(s.cum_revenue or 0),
        "cum_buyers": s.cum_buyers,
        "repeat_buyers": s.repeat_buyers,
        "ltv_per_acquired": float(s.ltv_per_acquired or 0),
    }


def _read_snapshot(db: Session, cohort_key: str) -> dict | None:
    rows = (
        db.query(LtvCohortSnapshot)
        .filter(LtvCohortSnapshot.cohort_key == cohort_key)
        .order_by(LtvCohortSnapshot.day_offset.asc())
        .all()
    )
    if not rows:
        return None
    return {
        "cohort_key": cohort_key,
        "cohort_month": rows[0].cohort_month,
        "cohort_source": rows[0].cohort_source,
        "size": rows[0].cohort_size,
        "computed_at": rows[0].computed_at.isoformat() if rows[0].computed_at else None,
        "points": [_snapshot_to_point(r) for r in rows],
    }


@router.get("/cohorts")
def list_cohorts_endpoint(db: Session = Depends(get_db)):
    """List all known cohorts. Source comes from MatchedConversion utm_source."""
    cohorts = cohort_ltv.list_cohorts(db)
    # decorate with last-snapshot freshness
    keys = [c["cohort_key"] for c in cohorts]
    latest = {}
    if keys:
        rows = (
            db.query(LtvCohortSnapshot.cohort_key, LtvCohortSnapshot.computed_at)
            .filter(LtvCohortSnapshot.cohort_key.in_(keys))
            .all()
        )
        for k, t in rows:
            if not latest.get(k) or (t and t > latest[k]):
                latest[k] = t
    for c in cohorts:
        t = latest.get(c["cohort_key"])
        c["last_computed_at"] = t.isoformat() if t else None
    return {"cohorts": cohorts}


@router.get("/cohorts/{cohort_key}")
def get_cohort_live(cohort_key: str, db: Session = Depends(get_db)):
    """Compute live — slow if the cohort is large. Prefer /snapshot for UI."""
    curve = cohort_ltv.compute_ltv_curve(cohort_key, db)
    if not curve["size"]:
        raise HTTPException(404, f"Cohort {cohort_key} has no members")
    return curve


@router.get("/cohorts/{cohort_key}/snapshot")
def get_cohort_snapshot(cohort_key: str, db: Session = Depends(get_db)):
    snap = _read_snapshot(db, cohort_key)
    if not snap:
        raise HTTPException(404, f"No snapshot for cohort {cohort_key}. POST /cohorts/recompute first.")
    return snap


@router.get("/cohorts/compare")
def compare_cohorts(
    keys: str = Query(..., description="Comma-separated cohort keys"),
    db: Session = Depends(get_db),
):
    parsed = [k.strip() for k in keys.split(",") if k.strip()]
    out = []
    missing = []
    for k in parsed:
        snap = _read_snapshot(db, k)
        if snap:
            out.append(snap)
        else:
            missing.append(k)
    return {"cohorts": out, "missing": missing}


@router.post("/cohorts/recompute")
def trigger_recompute(background: BackgroundTasks, cohort_key: str | None = None):
    """Snapshot one cohort (if cohort_key given) or all cohorts."""
    def _job():
        db = SessionLocal()
        try:
            if cohort_key:
                cohort_ltv.snapshot_cohort(cohort_key, db)
                logger.info(f"Snapshot recompute done for {cohort_key}")
            else:
                result = cohort_ltv.snapshot_all(db)
                logger.info(f"Snapshot recompute done: {result}")
        except Exception as e:
            logger.error(f"Cohort recompute failed: {e}", exc_info=True)
        finally:
            db.close()

    background.add_task(_job)
    return {"status": "started", "scope": cohort_key or "all"}
