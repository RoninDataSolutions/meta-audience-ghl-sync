"""
F6: Anomaly digest endpoint.

Wire into the daily email via services.anomaly_detector + email_service when
you want the digest sent — kept separate for v1 so the rules can be tuned
without affecting the existing email flow.
"""
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from services import anomaly_detector

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/anomalies")
def list_anomalies(
    account_id: str | None = None,
    window_days: int = Query(7, ge=1, le=30),
    db: Session = Depends(get_db),
):
    return anomaly_detector.detect_anomalies(
        account_id=account_id,
        db=db,
        window_days=window_days,
    )
