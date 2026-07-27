"""F9: Audience overlap endpoint."""
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from services import audience_overlap

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/audiences/overlap")
def get_overlap(
    account_id: str | None = None,
    min_jaccard: float = Query(0.0, ge=0, le=1),
    since: str | None = None,
    until: str | None = None,
    db: Session = Depends(get_db),
):
    return audience_overlap.pairwise_overlap(
        account_id=account_id,
        db=db,
        min_jaccard=min_jaccard,
        since=since,
        until=until,
    )
