"""
F3: Cohort LTV curves.

A buyer's cohort is determined by their *first* purchase date and the
utm_source we attributed to them at first conversion. For each cohort we
compute the LTV curve at fixed day_offsets {0, 7, 30, 60, 90, 180, 365}.

Public surface:
    list_cohorts(db)                         → [{cohort_key, size, first_purchase_month}, ...]
    compute_ltv_curve(cohort_key, db)        → {cohort_key, size, points: [...]}
    snapshot_cohort(cohort_key, db)          → persist curve to ltv_cohort_snapshots
    snapshot_all(db)                         → recompute every cohort
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from models import (
    ContactLtv,
    LtvCohortSnapshot,
    MatchedConversion,
    StripeTransaction,
)

logger = logging.getLogger(__name__)

DAY_OFFSETS: tuple[int, ...] = (0, 7, 30, 60, 90, 180, 365)


def _cohort_month(d: datetime | date) -> str:
    return d.strftime("%Y-%m")


def _source_for_contact(db: Session, ghl_contact_id: str) -> str:
    """Pick the earliest utm_source we have for this contact."""
    row = (
        db.query(MatchedConversion.ghl_utm_source)
        .filter(MatchedConversion.ghl_contact_id == ghl_contact_id)
        .filter(MatchedConversion.ghl_utm_source.isnot(None))
        .order_by(MatchedConversion.stripe_created_at.asc())
        .first()
    )
    if row and row[0]:
        return row[0].strip().lower() or "unknown"
    return "unknown"


def _cohort_key(month: str, source: str) -> str:
    return f"{month}|{source}"


def list_cohorts(db: Session) -> list[dict]:
    """
    Build the catalog of cohorts present in the data. Cheap — uses
    contact_ltv.first_purchase_at and joins to one MatchedConversion per
    contact for source.
    """
    buyers = (
        db.query(ContactLtv.ghl_contact_id, ContactLtv.first_purchase_at)
        .filter(ContactLtv.first_purchase_at.isnot(None))
        .all()
    )
    counts: dict[str, dict] = {}
    for contact_id, first_p in buyers:
        source = _source_for_contact(db, contact_id)
        month = _cohort_month(first_p)
        key = _cohort_key(month, source)
        entry = counts.setdefault(key, {
            "cohort_key": key,
            "cohort_month": month,
            "cohort_source": source,
            "size": 0,
        })
        entry["size"] += 1
    return sorted(counts.values(), key=lambda x: (x["cohort_month"], x["cohort_source"]))


def _cohort_members(db: Session, cohort_key: str) -> list[tuple[str, datetime]]:
    """Return (ghl_contact_id, first_purchase_at) for everyone in the cohort."""
    try:
        month, source = cohort_key.split("|", 1)
    except ValueError:
        return []

    buyers = (
        db.query(ContactLtv.ghl_contact_id, ContactLtv.first_purchase_at)
        .filter(ContactLtv.first_purchase_at.isnot(None))
        .all()
    )
    out: list[tuple[str, datetime]] = []
    for contact_id, first_p in buyers:
        if _cohort_month(first_p) != month:
            continue
        if _source_for_contact(db, contact_id) != source:
            continue
        out.append((contact_id, first_p))
    return out


def _txns_for_contacts(db: Session, contact_ids: Iterable[str]) -> list[tuple[str, datetime, int]]:
    ids = list(contact_ids)
    if not ids:
        return []
    rows = (
        db.query(
            StripeTransaction.ghl_contact_id,
            StripeTransaction.stripe_created_at,
            StripeTransaction.amount_cents,
            StripeTransaction.refunded_amount,
        )
        .filter(StripeTransaction.ghl_contact_id.in_(ids))
        .filter(StripeTransaction.status == "succeeded")
        .all()
    )
    return [
        (r.ghl_contact_id, r.stripe_created_at, (r.amount_cents or 0) - (r.refunded_amount or 0))
        for r in rows
    ]


def compute_ltv_curve(cohort_key: str, db: Session) -> dict:
    """
    Walk this cohort's members and compute (cum_revenue, cum_buyers,
    repeat_buyers, ltv_per_acquired) at each DAY_OFFSETS milestone.
    """
    members = _cohort_members(db, cohort_key)
    if not members:
        return {"cohort_key": cohort_key, "size": 0, "points": []}

    member_first: dict[str, datetime] = {cid: fp for cid, fp in members}
    cohort_size = len(members)
    txns = _txns_for_contacts(db, member_first.keys())

    # Bucket txns by contact, sorted by date.
    by_contact: dict[str, list[tuple[datetime, int]]] = {}
    for cid, ts, net_cents in txns:
        by_contact.setdefault(cid, []).append((ts, net_cents))
    for v in by_contact.values():
        v.sort(key=lambda x: x[0])

    today = datetime.now(timezone.utc)
    points: list[dict] = []
    for offset in DAY_OFFSETS:
        cum_cents = 0
        buyers_at = 0
        repeat_at = 0
        mature_members = 0  # cohort members whose first_purchase + offset has elapsed
        for cid, first_p in member_first.items():
            cutoff = first_p + timedelta(days=offset)
            # only count members whose offset window has matured
            if cutoff > today.replace(tzinfo=first_p.tzinfo):
                continue
            mature_members += 1
            contact_txns = by_contact.get(cid, [])
            in_window = [t for t in contact_txns if t[0] <= cutoff]
            if not in_window:
                continue
            buyers_at += 1
            if len(in_window) >= 2:
                repeat_at += 1
            cum_cents += sum(amt for _, amt in in_window)

        cum_revenue = Decimal(cum_cents) / Decimal(100)
        ltv_per_acquired = (
            cum_revenue / Decimal(mature_members) if mature_members > 0 else Decimal(0)
        )
        points.append({
            "day_offset": offset,
            "cohort_size": cohort_size,
            "mature_members": mature_members,
            "cum_revenue": float(cum_revenue),
            "cum_buyers": buyers_at,
            "repeat_buyers": repeat_at,
            "ltv_per_acquired": float(ltv_per_acquired),
        })

    return {
        "cohort_key": cohort_key,
        "size": cohort_size,
        "points": points,
    }


def snapshot_cohort(cohort_key: str, db: Session) -> dict:
    """Compute curve and upsert each point into ltv_cohort_snapshots."""
    curve = compute_ltv_curve(cohort_key, db)
    if not curve["points"]:
        return curve

    try:
        month, source = cohort_key.split("|", 1)
    except ValueError:
        month, source = cohort_key, "unknown"

    now = datetime.now(timezone.utc)
    rows = [
        {
            "cohort_key": cohort_key,
            "cohort_month": month,
            "cohort_source": source,
            "cohort_size": p["cohort_size"],
            "day_offset": p["day_offset"],
            "cum_revenue": p["cum_revenue"],
            "cum_buyers": p["cum_buyers"],
            "repeat_buyers": p["repeat_buyers"],
            "ltv_per_acquired": p["ltv_per_acquired"],
            "computed_at": now,
        }
        for p in curve["points"]
    ]
    stmt = pg_insert(LtvCohortSnapshot).values(rows)
    update_cols = {c.name: c for c in stmt.excluded if c.name not in {"id", "cohort_key", "day_offset"}}
    stmt = stmt.on_conflict_do_update(
        constraint="uq_cohort_day",
        set_=update_cols,
    )
    db.execute(stmt)
    db.commit()
    return curve


def snapshot_all(db: Session) -> dict:
    """Scheduler entrypoint: recompute every known cohort."""
    cohorts = list_cohorts(db)
    snapped = 0
    for c in cohorts:
        try:
            snapshot_cohort(c["cohort_key"], db)
            snapped += 1
        except Exception as e:
            logger.error(f"Cohort snapshot failed for {c['cohort_key']}: {e}", exc_info=True)
    logger.info(f"Cohort snapshot complete: {snapped}/{len(cohorts)} cohorts")
    return {"cohorts_total": len(cohorts), "cohorts_snapped": snapped}
