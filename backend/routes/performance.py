"""
F1: Read endpoints for Meta performance data.

Also exposes a manual /performance/pull trigger so we don't have to wait
for the nightly scheduler when testing.
"""
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import SessionLocal, get_db
from models import AdCreative, AdsetAudience, CampaignPerformance
from services import creative_matrix, meta_insights

logger = logging.getLogger(__name__)
router = APIRouter()


def _row_to_dict(r: CampaignPerformance) -> dict[str, Any]:
    return {
        "id": r.id,
        "account_id": r.account_id,
        "campaign_id": r.campaign_id,
        "campaign_name": r.campaign_name,
        "adset_id": r.adset_id,
        "adset_name": r.adset_name,
        "ad_id": r.ad_id,
        "ad_name": r.ad_name,
        "audience_id": r.audience_id,
        "date_start": r.date_start,
        "date_stop": r.date_stop,
        "breakdown_key": r.breakdown_key,
        "spend": float(r.spend) if r.spend else None,
        "impressions": r.impressions,
        "reach": r.reach,
        "frequency": float(r.frequency) if r.frequency else None,
        "clicks": r.clicks,
        "ctr": float(r.ctr) if r.ctr else None,
        "cpm": float(r.cpm) if r.cpm else None,
        "cpc": float(r.cpc) if r.cpc else None,
        "conversions": r.conversions,
        "conversion_value": float(r.conversion_value) if r.conversion_value else None,
        "roas": float(r.roas) if r.roas else None,
    }


def _creative_to_dict(c: AdCreative) -> dict[str, Any]:
    return {
        "id": c.id,
        "account_id": c.account_id,
        "creative_id": c.creative_id,
        "ad_id": c.ad_id,
        "name": c.name,
        "format": c.format,
        "thumbnail_url": c.thumbnail_url,
        "video_id": c.video_id,
        "primary_text": c.primary_text,
        "headline": c.headline,
    }


def _resolve_range(range_str: str | None, since: str | None, until: str | None) -> tuple[str, str]:
    if since and until:
        return since, until
    days = 30
    if range_str and range_str.endswith("d") and range_str[:-1].isdigit():
        days = int(range_str[:-1])
    today = date.today()
    return (today - timedelta(days=days)).isoformat(), today.isoformat()


@router.get("/performance/campaigns")
def list_campaign_performance(
    account_id: str | None = None,
    range: str | None = "30d",
    since: str | None = None,
    until: str | None = None,
    db: Session = Depends(get_db),
):
    s, u = _resolve_range(range, since, until)
    q = (
        db.query(
            CampaignPerformance.campaign_id,
            CampaignPerformance.campaign_name,
            func.sum(CampaignPerformance.spend).label("spend"),
            func.sum(CampaignPerformance.impressions).label("impressions"),
            func.sum(CampaignPerformance.clicks).label("clicks"),
            func.sum(CampaignPerformance.conversions).label("conversions"),
            func.sum(CampaignPerformance.conversion_value).label("conversion_value"),
        )
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= s)
        .filter(CampaignPerformance.date_start <= u)
    )
    if account_id:
        q = q.filter(CampaignPerformance.account_id == account_id)
    q = q.group_by(CampaignPerformance.campaign_id, CampaignPerformance.campaign_name)

    out = []
    for row in q.all():
        spend = float(row.spend or 0)
        conv_value = float(row.conversion_value or 0)
        out.append({
            "campaign_id": row.campaign_id,
            "campaign_name": row.campaign_name,
            "spend": spend,
            "impressions": int(row.impressions or 0),
            "clicks": int(row.clicks or 0),
            "conversions": int(row.conversions or 0),
            "conversion_value": conv_value,
            "roas": (conv_value / spend) if spend > 0 else None,
        })
    return {"since": s, "until": u, "campaigns": out}


@router.get("/performance/ads/{ad_id}")
def get_ad_performance(
    ad_id: str,
    range: str | None = "30d",
    since: str | None = None,
    until: str | None = None,
    db: Session = Depends(get_db),
):
    s, u = _resolve_range(range, since, until)
    rows = (
        db.query(CampaignPerformance)
        .filter(CampaignPerformance.ad_id == ad_id)
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= s)
        .filter(CampaignPerformance.date_start <= u)
        .order_by(CampaignPerformance.date_start.asc())
        .all()
    )
    if not rows:
        raise HTTPException(404, f"No performance data for ad {ad_id} in range {s}..{u}")
    return {"ad_id": ad_id, "since": s, "until": u, "series": [_row_to_dict(r) for r in rows]}


@router.get("/performance/audiences/{audience_id}")
def get_audience_performance(
    audience_id: str,
    range: str | None = "30d",
    since: str | None = None,
    until: str | None = None,
    account_id: str | None = None,
    db: Session = Depends(get_db),
):
    """
    Daily series for an audience, summed across every adset that includes it.
    Excluded-audience adsets are ignored (they don't contribute spend *to*
    this audience, they spend *against* it).

    Caveat: an adset that targets multiple audiences will have its spend
    double-counted across each one. Use the `adsets` field to see the
    contributing adsets if you need to deduplicate.
    """
    s, u = _resolve_range(range, since, until)

    adset_q = (
        db.query(AdsetAudience.adset_id)
        .filter(AdsetAudience.audience_id == audience_id)
        .filter(AdsetAudience.relation == "included")
    )
    if account_id:
        adset_q = adset_q.filter(AdsetAudience.account_id == account_id)
    adset_ids = [a.adset_id for a in adset_q.all()]

    if not adset_ids:
        return {
            "audience_id": audience_id,
            "since": s,
            "until": u,
            "adsets": [],
            "series": [],
            "note": "No adsets currently target this audience.",
        }

    daily = (
        db.query(
            CampaignPerformance.date_start,
            func.sum(CampaignPerformance.spend).label("spend"),
            func.sum(CampaignPerformance.impressions).label("impressions"),
            func.sum(CampaignPerformance.clicks).label("clicks"),
            func.sum(CampaignPerformance.conversions).label("conversions"),
            func.sum(CampaignPerformance.conversion_value).label("conversion_value"),
        )
        .filter(CampaignPerformance.adset_id.in_(adset_ids))
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= s)
        .filter(CampaignPerformance.date_start <= u)
        .group_by(CampaignPerformance.date_start)
        .order_by(CampaignPerformance.date_start.asc())
        .all()
    )

    series = []
    for d in daily:
        spend = float(d.spend or 0)
        conv_value = float(d.conversion_value or 0)
        series.append({
            "date": d.date_start,
            "spend": spend,
            "impressions": int(d.impressions or 0),
            "clicks": int(d.clicks or 0),
            "conversions": int(d.conversions or 0),
            "conversion_value": conv_value,
            "roas": (conv_value / spend) if spend > 0 else None,
        })

    return {
        "audience_id": audience_id,
        "since": s,
        "until": u,
        "adsets": adset_ids,
        "series": series,
    }


@router.get("/performance/creatives")
def list_creatives(
    account_id: str | None = None,
    db: Session = Depends(get_db),
):
    q = db.query(AdCreative)
    if account_id:
        q = q.filter(AdCreative.account_id == account_id)
    return {"creatives": [_creative_to_dict(c) for c in q.all()]}


@router.get("/performance/creative-matrix")
def get_creative_matrix(
    account_id: str | None = None,
    range: str | None = "30d",
    since: str | None = None,
    until: str | None = None,
    db: Session = Depends(get_db),
):
    """
    Creative × audience performance grid. Cells contain spend/CTR/CPA/ROAS
    over the window. See `caveats.multi_audience_adsets` for double-counting.
    """
    s, u = _resolve_range(range, since, until)
    return creative_matrix.build_matrix(db, account_id, s, u)


@router.post("/performance/pull")
async def trigger_pull(
    background: BackgroundTasks,
    account_id: str | None = None,
    days_back: int = Query(7, ge=1, le=90),
):
    """Manual trigger so we can test without waiting for the nightly job."""
    async def _job():
        db = SessionLocal()
        try:
            result = await meta_insights.run_nightly(account_id, db, days_back=days_back)
            logger.info(f"Manual insights pull complete: {result}")
        except Exception as e:
            logger.error(f"Manual insights pull failed: {e}", exc_info=True)
        finally:
            db.close()

    background.add_task(_job)
    return {"status": "started", "account_id": account_id or "default", "days_back": days_back}
