"""
F5: Creative ↔ audience performance matrix.

Builds a 2D grid of (creative × audience) cells, each holding aggregated
performance over the requested window.

Same double-counting caveat as F1.1: if an adset targets multiple audiences,
each of those audiences gets credited with the adset's full spend. Surfaced
in the response as `caveats`.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import AdCreative, AdsetAudience, CampaignPerformance

logger = logging.getLogger(__name__)


def _cell() -> dict:
    return {
        "spend": 0.0,
        "impressions": 0,
        "clicks": 0,
        "conversions": 0,
        "conversion_value": 0.0,
    }


def _finalize(cell: dict) -> dict:
    spend = cell["spend"]
    impressions = cell["impressions"]
    return {
        **cell,
        "ctr": (cell["clicks"] / impressions) if impressions > 0 else None,
        "cpa": (spend / cell["conversions"]) if cell["conversions"] > 0 else None,
        "roas": (cell["conversion_value"] / spend) if spend > 0 else None,
    }


def build_matrix(
    db: Session,
    account_id: str | None,
    since: str,
    until: str,
) -> dict[str, Any]:
    """
    Returns:
      {
        rows: [{creative_id, name, format, thumbnail_url}, ...],
        cols: [{audience_id}, ...],
        cells: {creative_id: {audience_id: {spend, ctr, roas, ...}}},
        totals: {creative_id: ..., audience_id: ...},
      }
    """
    # 1. Aggregate performance per (ad_id, adset_id) over the window.
    perf_q = (
        db.query(
            CampaignPerformance.ad_id,
            CampaignPerformance.adset_id,
            func.sum(CampaignPerformance.spend).label("spend"),
            func.sum(CampaignPerformance.impressions).label("impressions"),
            func.sum(CampaignPerformance.clicks).label("clicks"),
            func.sum(CampaignPerformance.conversions).label("conversions"),
            func.sum(CampaignPerformance.conversion_value).label("conversion_value"),
        )
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= since)
        .filter(CampaignPerformance.date_start <= until)
        .filter(CampaignPerformance.ad_id.isnot(None))
    )
    if account_id:
        perf_q = perf_q.filter(CampaignPerformance.account_id == account_id)
    perf_q = perf_q.group_by(CampaignPerformance.ad_id, CampaignPerformance.adset_id)

    perf_rows = perf_q.all()

    # 2. Build ad_id → creative lookup.
    ad_ids = list({r.ad_id for r in perf_rows if r.ad_id})
    creatives_q = db.query(AdCreative).filter(AdCreative.ad_id.in_(ad_ids)) if ad_ids else None
    creative_by_ad: dict[str, AdCreative] = {}
    if creatives_q is not None:
        for c in creatives_q.all():
            if c.ad_id:
                creative_by_ad[c.ad_id] = c

    # 3. Build adset_id → [audience_id, ...] lookup (included only).
    adset_ids = list({r.adset_id for r in perf_rows if r.adset_id})
    if not adset_ids:
        return {"rows": [], "cols": [], "cells": {}, "totals": {}, "since": since, "until": until}

    aa_q = (
        db.query(AdsetAudience.adset_id, AdsetAudience.audience_id)
        .filter(AdsetAudience.adset_id.in_(adset_ids))
        .filter(AdsetAudience.relation == "included")
    )
    if account_id:
        aa_q = aa_q.filter(AdsetAudience.account_id == account_id)
    audiences_by_adset: dict[str, list[str]] = {}
    for adset_id, aud_id in aa_q.all():
        audiences_by_adset.setdefault(adset_id, []).append(aud_id)

    # 4. Walk rows, attributing each (ad, adset) to (creative, audience) cells.
    cells: dict[str, dict[str, dict]] = {}
    creative_totals: dict[str, dict] = {}
    audience_totals: dict[str, dict] = {}
    creative_rows: dict[str, AdCreative] = {}
    audience_cols: set[str] = set()
    multi_audience_adsets: set[str] = set()

    for r in perf_rows:
        creative = creative_by_ad.get(r.ad_id)
        if not creative:
            continue
        creative_id = creative.creative_id
        creative_rows[creative_id] = creative

        audience_ids = audiences_by_adset.get(r.adset_id, [])
        if len(audience_ids) > 1:
            multi_audience_adsets.add(r.adset_id)

        spend = float(r.spend or 0)
        impressions = int(r.impressions or 0)
        clicks = int(r.clicks or 0)
        conversions = int(r.conversions or 0)
        conv_value = float(r.conversion_value or 0)

        for aud_id in audience_ids:
            audience_cols.add(aud_id)
            row = cells.setdefault(creative_id, {})
            cell = row.setdefault(aud_id, _cell())
            cell["spend"] += spend
            cell["impressions"] += impressions
            cell["clicks"] += clicks
            cell["conversions"] += conversions
            cell["conversion_value"] += conv_value

            ctot = creative_totals.setdefault(creative_id, _cell())
            ctot["spend"] += spend
            ctot["impressions"] += impressions
            ctot["clicks"] += clicks
            ctot["conversions"] += conversions
            ctot["conversion_value"] += conv_value

            atot = audience_totals.setdefault(aud_id, _cell())
            atot["spend"] += spend
            atot["impressions"] += impressions
            atot["clicks"] += clicks
            atot["conversions"] += conversions
            atot["conversion_value"] += conv_value

    # 5. Finalize derived metrics.
    cells_out = {
        cid: {aid: _finalize(c) for aid, c in row.items()}
        for cid, row in cells.items()
    }
    creative_totals_out = {cid: _finalize(t) for cid, t in creative_totals.items()}
    audience_totals_out = {aid: _finalize(t) for aid, t in audience_totals.items()}

    rows_out = [
        {
            "creative_id": cid,
            "name": cr.name,
            "format": cr.format,
            "thumbnail_url": cr.thumbnail_url,
            "ad_id": cr.ad_id,
        }
        for cid, cr in creative_rows.items()
    ]
    rows_out.sort(key=lambda x: creative_totals_out.get(x["creative_id"], {}).get("spend", 0), reverse=True)
    cols_out = [{"audience_id": aid} for aid in sorted(audience_cols)]

    return {
        "since": since,
        "until": until,
        "rows": rows_out,
        "cols": cols_out,
        "cells": cells_out,
        "totals": {
            "creatives": creative_totals_out,
            "audiences": audience_totals_out,
        },
        "caveats": {
            "multi_audience_adsets": sorted(multi_audience_adsets),
            "note": (
                "Adsets targeting multiple audiences have their spend credited "
                "to each — totals row-sum/col-sum may exceed account total."
            ) if multi_audience_adsets else None,
        },
    }
