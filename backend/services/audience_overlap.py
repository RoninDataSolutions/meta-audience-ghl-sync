"""
F9: Audience overlap detector.

We don't query Meta's overlap API — instead we use what we already know:
which GHL contacts went into which custom audience, sourced from
SyncContact rows joined to SyncRun.meta_audience_id.

For each pair of audiences A, B:
    jaccard = |A ∩ B| / |A ∪ B|
    weighted_overlap = jaccard * (spend_A + spend_B)

Lookalike audiences are not analyzable this way (Meta builds the members,
we don't see them). The endpoint returns custom-audience overlap only and
documents the gap.

Public surface:
    pairwise_overlap(account_id, db, min_spend=0)
        → {audiences: [...], pairs: [{a, b, jaccard, intersection, ...}]}
"""
from __future__ import annotations

import logging
from itertools import combinations
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import CampaignPerformance, SyncContact, SyncRun

logger = logging.getLogger(__name__)


def _latest_membership_by_audience(db: Session) -> dict[str, set[str]]:
    """
    Map meta_audience_id → set of GHL contact IDs from the *latest* successful
    SyncRun for that audience. Older runs are ignored (audiences are
    refreshed in place, so the latest membership is the live one).
    """
    latest_run_ids = (
        db.query(
            SyncRun.meta_audience_id,
            func.max(SyncRun.id).label("max_id"),
        )
        .filter(SyncRun.meta_audience_id.isnot(None))
        .filter(SyncRun.status == "success")
        .group_by(SyncRun.meta_audience_id)
    ).subquery()

    rows = (
        db.query(SyncRun.meta_audience_id, SyncContact.ghl_contact_id)
        .join(SyncContact, SyncContact.sync_run_id == SyncRun.id)
        .join(latest_run_ids, latest_run_ids.c.max_id == SyncRun.id)
        .filter(SyncContact.meta_matched.is_(True))
        .all()
    )
    out: dict[str, set[str]] = {}
    for aud_id, contact_id in rows:
        out.setdefault(aud_id, set()).add(contact_id)
    return out


def _spend_by_audience(
    db: Session,
    account_id: str | None,
    audience_ids: Iterable[str],
    since: str | None,
    until: str | None,
) -> dict[str, float]:
    """
    Lifetime or windowed spend per audience via AdsetAudience join.
    Same multi-audience-adset double-counting caveat as F1.1.
    """
    from models import AdsetAudience
    aids = list(audience_ids)
    if not aids:
        return {}

    q = (
        db.query(
            AdsetAudience.audience_id,
            func.sum(CampaignPerformance.spend).label("spend"),
        )
        .join(CampaignPerformance, CampaignPerformance.adset_id == AdsetAudience.adset_id)
        .filter(AdsetAudience.audience_id.in_(aids))
        .filter(AdsetAudience.relation == "included")
        .filter(CampaignPerformance.breakdown_key == "")
    )
    if account_id:
        q = q.filter(CampaignPerformance.account_id == account_id)
    if since:
        q = q.filter(CampaignPerformance.date_start >= since)
    if until:
        q = q.filter(CampaignPerformance.date_start <= until)
    q = q.group_by(AdsetAudience.audience_id)
    return {row.audience_id: float(row.spend or 0) for row in q.all()}


def pairwise_overlap(
    account_id: str | None,
    db: Session,
    min_jaccard: float = 0.0,
    since: str | None = None,
    until: str | None = None,
) -> dict:
    membership = _latest_membership_by_audience(db)
    audience_ids = list(membership.keys())

    spend = _spend_by_audience(db, account_id, audience_ids, since, until)

    audiences = [
        {
            "audience_id": aid,
            "members": len(membership[aid]),
            "spend": round(spend.get(aid, 0.0), 2),
        }
        for aid in audience_ids
    ]
    audiences.sort(key=lambda x: x["spend"], reverse=True)

    pairs = []
    for a, b in combinations(audience_ids, 2):
        set_a, set_b = membership[a], membership[b]
        union = set_a | set_b
        if not union:
            continue
        inter = set_a & set_b
        jaccard = len(inter) / len(union)
        if jaccard < min_jaccard:
            continue
        spend_a = spend.get(a, 0.0)
        spend_b = spend.get(b, 0.0)
        pairs.append({
            "a": a,
            "b": b,
            "intersection": len(inter),
            "union": len(union),
            "jaccard": round(jaccard, 4),
            "weighted_overlap": round(jaccard * (spend_a + spend_b), 2),
            "spend_a": round(spend_a, 2),
            "spend_b": round(spend_b, 2),
        })
    pairs.sort(key=lambda p: p["weighted_overlap"], reverse=True)

    return {
        "account_id": account_id or "default",
        "audiences": audiences,
        "pairs": pairs,
        "note": (
            "Lookalike audiences are omitted — Meta builds their members, we "
            "don't see them. Custom-audience overlap only."
        ),
    }
