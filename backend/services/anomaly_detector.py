"""
F6: Anomaly digest.

Threshold rules over CampaignPerformance:
  - CPL up >25% WoW per adset (with spend ≥ MIN_SPEND_USD this week)
  - Frequency >3.5 over the last 7 days per adset
  - ROAS drop >30% WoW per adset
  - Spend pacing vs prior week ±20% per campaign

ML-based detection is deferred until we have enough history to fit anything.

Public surface:
    detect_anomalies(account_id, db, window_days=7) → {generated_at, anomalies: [...]}
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import CampaignPerformance

logger = logging.getLogger(__name__)

# Tunables — keep here so they're one edit away.
CPL_INCREASE_PCT = 0.25
ROAS_DROP_PCT = 0.30
FREQUENCY_MAX = 3.5
SPEND_PACING_PCT = 0.20
MIN_SPEND_USD = 50  # ignore noisy low-spend adsets


def _aggregate_adset(
    db: Session,
    account_id: str | None,
    since: str,
    until: str,
) -> dict[str, dict]:
    """Aggregate per-adset totals for a window. Returns {adset_id: metrics}."""
    q = (
        db.query(
            CampaignPerformance.adset_id,
            CampaignPerformance.adset_name,
            CampaignPerformance.campaign_id,
            CampaignPerformance.campaign_name,
            func.sum(CampaignPerformance.spend).label("spend"),
            func.sum(CampaignPerformance.impressions).label("impressions"),
            func.sum(CampaignPerformance.reach).label("reach"),
            func.sum(CampaignPerformance.clicks).label("clicks"),
            func.sum(CampaignPerformance.conversions).label("conversions"),
            func.sum(CampaignPerformance.conversion_value).label("conversion_value"),
        )
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= since)
        .filter(CampaignPerformance.date_start <= until)
        .filter(CampaignPerformance.adset_id.isnot(None))
    )
    if account_id:
        q = q.filter(CampaignPerformance.account_id == account_id)
    q = q.group_by(
        CampaignPerformance.adset_id,
        CampaignPerformance.adset_name,
        CampaignPerformance.campaign_id,
        CampaignPerformance.campaign_name,
    )

    out: dict[str, dict] = {}
    for row in q.all():
        spend = float(row.spend or 0)
        conv = int(row.conversions or 0)
        conv_value = float(row.conversion_value or 0)
        reach = int(row.reach or 0)
        impr = int(row.impressions or 0)
        out[row.adset_id] = {
            "adset_id": row.adset_id,
            "adset_name": row.adset_name,
            "campaign_id": row.campaign_id,
            "campaign_name": row.campaign_name,
            "spend": spend,
            "impressions": impr,
            "reach": reach,
            "frequency": (impr / reach) if reach > 0 else None,
            "clicks": int(row.clicks or 0),
            "conversions": conv,
            "conversion_value": conv_value,
            "cpl": (spend / conv) if conv > 0 else None,
            "roas": (conv_value / spend) if spend > 0 else None,
        }
    return out


def _campaign_spend(
    db: Session,
    account_id: str | None,
    since: str,
    until: str,
) -> dict[str, dict]:
    q = (
        db.query(
            CampaignPerformance.campaign_id,
            CampaignPerformance.campaign_name,
            func.sum(CampaignPerformance.spend).label("spend"),
        )
        .filter(CampaignPerformance.breakdown_key == "")
        .filter(CampaignPerformance.date_start >= since)
        .filter(CampaignPerformance.date_start <= until)
        .filter(CampaignPerformance.campaign_id.isnot(None))
    )
    if account_id:
        q = q.filter(CampaignPerformance.account_id == account_id)
    q = q.group_by(CampaignPerformance.campaign_id, CampaignPerformance.campaign_name)
    return {
        r.campaign_id: {
            "campaign_id": r.campaign_id,
            "campaign_name": r.campaign_name,
            "spend": float(r.spend or 0),
        }
        for r in q.all()
    }


def _pct_change(curr: float | None, prev: float | None) -> float | None:
    if curr is None or prev is None or prev == 0:
        return None
    return (curr - prev) / prev


def detect_anomalies(
    account_id: str | None,
    db: Session,
    window_days: int = 7,
) -> dict[str, Any]:
    today = date.today()
    curr_until = today
    curr_since = today - timedelta(days=window_days - 1)
    prev_until = curr_since - timedelta(days=1)
    prev_since = prev_until - timedelta(days=window_days - 1)

    curr_adsets = _aggregate_adset(db, account_id, curr_since.isoformat(), curr_until.isoformat())
    prev_adsets = _aggregate_adset(db, account_id, prev_since.isoformat(), prev_until.isoformat())
    curr_camps = _campaign_spend(db, account_id, curr_since.isoformat(), curr_until.isoformat())
    prev_camps = _campaign_spend(db, account_id, prev_since.isoformat(), prev_until.isoformat())

    anomalies: list[dict] = []

    for adset_id, c in curr_adsets.items():
        if c["spend"] < MIN_SPEND_USD:
            continue
        p = prev_adsets.get(adset_id)

        # Frequency cap
        if c.get("frequency") is not None and c["frequency"] > FREQUENCY_MAX:
            anomalies.append({
                "severity": "warning",
                "rule": "frequency_high",
                "entity_type": "adset",
                "entity_id": adset_id,
                "entity_name": c["adset_name"],
                "message": (
                    f"Frequency on adset '{c['adset_name']}' hit "
                    f"{c['frequency']:.2f} (cap {FREQUENCY_MAX})"
                ),
                "metrics": {"frequency": round(c["frequency"], 2)},
            })

        if not p or p["spend"] < MIN_SPEND_USD:
            continue

        # CPL increase
        cpl_change = _pct_change(c.get("cpl"), p.get("cpl"))
        if cpl_change is not None and cpl_change > CPL_INCREASE_PCT:
            anomalies.append({
                "severity": "warning" if cpl_change < 0.5 else "critical",
                "rule": "cpl_spike",
                "entity_type": "adset",
                "entity_id": adset_id,
                "entity_name": c["adset_name"],
                "message": (
                    f"CPL on '{c['adset_name']}' up {cpl_change * 100:.0f}% "
                    f"WoW (${p['cpl']:.2f} → ${c['cpl']:.2f})"
                ),
                "metrics": {
                    "cpl_prev": round(p["cpl"], 2),
                    "cpl_curr": round(c["cpl"], 2),
                    "change_pct": round(cpl_change, 3),
                },
            })

        # ROAS drop
        roas_change = _pct_change(c.get("roas"), p.get("roas"))
        if roas_change is not None and roas_change < -ROAS_DROP_PCT:
            anomalies.append({
                "severity": "warning" if roas_change > -0.5 else "critical",
                "rule": "roas_drop",
                "entity_type": "adset",
                "entity_id": adset_id,
                "entity_name": c["adset_name"],
                "message": (
                    f"ROAS on '{c['adset_name']}' down {-roas_change * 100:.0f}% "
                    f"WoW ({p['roas']:.2f}x → {c['roas']:.2f}x)"
                ),
                "metrics": {
                    "roas_prev": round(p["roas"], 2),
                    "roas_curr": round(c["roas"], 2),
                    "change_pct": round(roas_change, 3),
                },
            })

    # Campaign-level spend pacing
    for camp_id, c in curr_camps.items():
        p = prev_camps.get(camp_id)
        if not p or p["spend"] < MIN_SPEND_USD:
            continue
        pace = _pct_change(c["spend"], p["spend"])
        if pace is not None and abs(pace) > SPEND_PACING_PCT:
            direction = "up" if pace > 0 else "down"
            anomalies.append({
                "severity": "info",
                "rule": "spend_pacing",
                "entity_type": "campaign",
                "entity_id": camp_id,
                "entity_name": c["campaign_name"],
                "message": (
                    f"Spend on '{c['campaign_name']}' {direction} "
                    f"{abs(pace) * 100:.0f}% WoW (${p['spend']:.0f} → ${c['spend']:.0f})"
                ),
                "metrics": {
                    "spend_prev": round(p["spend"], 2),
                    "spend_curr": round(c["spend"], 2),
                    "change_pct": round(pace, 3),
                },
            })

    # Sort: critical → warning → info
    sev_order = {"critical": 0, "warning": 1, "info": 2}
    anomalies.sort(key=lambda a: sev_order.get(a["severity"], 99))

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "account_id": account_id or "default",
        "window": {
            "current": {"since": curr_since.isoformat(), "until": curr_until.isoformat()},
            "previous": {"since": prev_since.isoformat(), "until": prev_until.isoformat()},
        },
        "anomalies": anomalies,
        "counts": {
            "total": len(anomalies),
            "critical": sum(1 for a in anomalies if a["severity"] == "critical"),
            "warning": sum(1 for a in anomalies if a["severity"] == "warning"),
            "info": sum(1 for a in anomalies if a["severity"] == "info"),
        },
    }
