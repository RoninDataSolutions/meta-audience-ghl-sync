"""F8: Spend reconciler endpoint."""
import logging
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from services import spend_reconciler

logger = logging.getLogger(__name__)
router = APIRouter()


def _resolve_range(range_str: str | None, since: str | None, until: str | None) -> tuple[str, str]:
    if since and until:
        return since, until
    days = 30
    if range_str and range_str.endswith("d") and range_str[:-1].isdigit():
        days = int(range_str[:-1])
    today = date.today()
    return (today - timedelta(days=days)).isoformat(), today.isoformat()


@router.get("/reconciler/roas")
def get_reconciler_roas(
    account_id: str | None = None,
    range: str | None = "30d",
    since: str | None = None,
    until: str | None = None,
    db: Session = Depends(get_db),
):
    s, u = _resolve_range(range, since, until)
    return spend_reconciler.reconcile(account_id, s, u, db)
