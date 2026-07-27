"""
Attribution health endpoints.

GET  /api/health/attribution        → JSON snapshot (default 24h window)
POST /api/health/attribution/email  → run check + email the report immediately
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db
from services.attribution_watcher import build_attribution_report, run_daily_check

router = APIRouter()


@router.get("/health/attribution")
def attribution_health(
    hours: int = Query(24, ge=1, le=720),
    db: Session = Depends(get_db),
):
    """Return the attribution-health snapshot. No side effects."""
    report = build_attribution_report(db, hours=hours)
    return report.to_dict()


@router.post("/health/attribution/email")
def attribution_health_email(
    force: bool = Query(False, description="Send email even if severity is 'ok'"),
    db: Session = Depends(get_db),
):
    """Run the daily check and email the report.

    Useful for the initial verification run (`?force=true`) and for manually
    re-running the watcher between scheduled cron firings.
    """
    try:
        report = run_daily_check(db, send_email_on_ok=force)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Watcher failed: {e}")
    return {
        "emailed": report.severity != "ok" or force,
        "report": report.to_dict(),
    }
