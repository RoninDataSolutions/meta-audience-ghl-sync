"""
F4: LTV/CAC forecast endpoints.
"""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from services import ltv_forecast

logger = logging.getLogger(__name__)
router = APIRouter()


class LtvForecastRequest(BaseModel):
    cohort_key: str
    horizon_days: int = Field(..., description="One of {30, 60, 90, 180, 365}")
    anchor_days: int = Field(7, description="Reference offset already observed")


class CacPaybackRequest(BaseModel):
    cohort_key: str
    cac: float = Field(..., gt=0, description="Customer acquisition cost in dollars")
    anchor_days: int = 7


@router.post("/forecast/ltv")
def forecast_ltv(req: LtvForecastRequest, db: Session = Depends(get_db)):
    return ltv_forecast.project_ltv(
        cohort_key=req.cohort_key,
        horizon_days=req.horizon_days,
        anchor_days=req.anchor_days,
        db=db,
    )


@router.post("/forecast/cac-payback")
def forecast_cac_payback(req: CacPaybackRequest, db: Session = Depends(get_db)):
    return ltv_forecast.project_cac_payback(
        cohort_key=req.cohort_key,
        cac=req.cac,
        anchor_days=req.anchor_days,
        db=db,
    )
