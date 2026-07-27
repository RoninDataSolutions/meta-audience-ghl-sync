"""
F1: Meta Insights ingester.

Nightly pull of /insights, /ads, /adcreatives → Postgres. Idempotent on
(account_id, ad_id, date_start, breakdown_key) so reruns are safe.

Public surface:
    pull_insights(account_id, since, until, db)  → dict summary
    sync_creatives(account_id, db)               → dict summary
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from clients import meta_client
from models import AdCreative, AdsetAudience, CampaignPerformance
from services.credential_resolver import resolve

logger = logging.getLogger(__name__)

# Action types Meta returns under `actions` / `action_values`. We collapse
# any of these into our `conversions` / `conversion_value` columns.
CONVERSION_ACTION_TYPES = {
    "purchase",
    "offsite_conversion.fb_pixel_purchase",
    "omni_purchase",
    "web_in_store_purchase",
}


def _to_decimal(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except Exception:
        return None


def _to_int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except Exception:
        return None


def _sum_action(actions: list[dict] | None, key: str = "value") -> Decimal:
    """Sum the requested numeric field across conversion-type actions."""
    if not actions:
        return Decimal("0")
    total = Decimal("0")
    for a in actions:
        if a.get("action_type") in CONVERSION_ACTION_TYPES:
            v = _to_decimal(a.get(key))
            if v is not None:
                total += v
    return total


def _breakdown_key(row: dict, breakdowns: list[str] | None) -> str:
    if not breakdowns:
        return ""
    parts = [f"{b}:{row.get(b, '')}" for b in breakdowns]
    return "|".join(parts)


def _normalize_perf_row(
    row: dict,
    account_id: str,
    breakdowns: list[str] | None,
) -> dict:
    conversions = _sum_action(row.get("actions"))
    conv_value = _sum_action(row.get("action_values"))
    spend = _to_decimal(row.get("spend")) or Decimal("0")
    roas = (conv_value / spend) if spend > 0 and conv_value > 0 else None

    return {
        "account_id": account_id,
        "campaign_id": row.get("campaign_id"),
        "campaign_name": row.get("campaign_name"),
        "adset_id": row.get("adset_id"),
        "adset_name": row.get("adset_name"),
        "ad_id": row.get("ad_id"),
        "ad_name": row.get("ad_name"),
        "audience_id": None,  # populated later when we join via adset targeting
        "date_start": row.get("date_start"),
        "date_stop": row.get("date_stop"),
        "breakdown_key": _breakdown_key(row, breakdowns),
        "spend": spend if spend > 0 else None,
        "impressions": _to_int(row.get("impressions")),
        "reach": _to_int(row.get("reach")),
        "frequency": _to_decimal(row.get("frequency")),
        "clicks": _to_int(row.get("clicks")),
        "ctr": _to_decimal(row.get("ctr")),
        "cpm": _to_decimal(row.get("cpm")),
        "cpc": _to_decimal(row.get("cpc")),
        "conversions": int(conversions) if conversions > 0 else None,
        "conversion_value": conv_value if conv_value > 0 else None,
        "roas": roas,
        "raw": row,
        "fetched_at": datetime.now(timezone.utc),
    }


def _upsert_perf(db: Session, rows: list[dict]) -> int:
    """Upsert performance rows; returns number processed."""
    if not rows:
        return 0
    stmt = pg_insert(CampaignPerformance).values(rows)
    update_cols = {
        c.name: c
        for c in stmt.excluded
        if c.name not in {"id", "account_id", "ad_id", "date_start", "breakdown_key"}
    }
    stmt = stmt.on_conflict_do_update(
        constraint="uq_perf_ad_day_breakdown",
        set_=update_cols,
    )
    db.execute(stmt)
    db.commit()
    return len(rows)


async def pull_insights(
    account_id: str | None,
    since: date | str,
    until: date | str,
    db: Session,
    breakdowns: list[str] | None = None,
) -> dict:
    """
    Pull insights for one breakdown configuration and upsert to Postgres.
    Default breakdowns=None → totals per ad per day.
    """
    creds = resolve(account_id=account_id, db=db)
    resolved_account = account_id or "default"

    since_s = since.isoformat() if isinstance(since, date) else since
    until_s = until.isoformat() if isinstance(until, date) else until

    logger.info(
        f"Pulling Meta insights account={resolved_account} "
        f"range={since_s}..{until_s} breakdowns={breakdowns or 'none'}"
    )

    raw_rows = await meta_client.get_insights(
        since=since_s,
        until=until_s,
        creds=creds,
        level="ad",
        breakdowns=breakdowns,
        time_increment=1,
    )

    normalized = [_normalize_perf_row(r, resolved_account, breakdowns) for r in raw_rows]
    written = _upsert_perf(db, normalized)

    logger.info(
        f"Insights pull done account={resolved_account}: "
        f"{written} rows ({len(raw_rows)} raw)"
    )
    return {
        "account_id": resolved_account,
        "since": since_s,
        "until": until_s,
        "breakdowns": breakdowns or [],
        "rows_written": written,
        "rows_raw": len(raw_rows),
    }


def _creative_format(c: dict) -> str | None:
    if c.get("video_id"):
        return "video"
    spec = c.get("object_story_spec") or {}
    if spec.get("video_data"):
        return "video"
    if spec.get("link_data", {}).get("child_attachments"):
        return "carousel"
    if spec.get("link_data") or spec.get("photo_data"):
        return "image"
    return None


def _creative_text(c: dict) -> tuple[str | None, str | None]:
    """(primary_text, headline) — best-effort extraction across creative shapes."""
    spec = c.get("object_story_spec") or {}
    link = spec.get("link_data") or {}
    video = spec.get("video_data") or {}
    return (
        link.get("message") or video.get("message"),
        link.get("name") or video.get("title"),
    )


def _asset_hash(c: dict) -> str:
    """Stable hash across (video_id|thumbnail|object_story_id)."""
    seed = "|".join(
        str(c.get(k) or "")
        for k in ("video_id", "thumbnail_url", "effective_object_story_id")
    )
    return hashlib.sha1(seed.encode()).hexdigest()


def _normalize_creative(c: dict, account_id: str, ad_id: str | None) -> dict:
    primary, headline = _creative_text(c)
    return {
        "account_id": account_id,
        "creative_id": c["id"],
        "ad_id": ad_id,
        "name": c.get("name"),
        "format": _creative_format(c),
        "thumbnail_url": c.get("thumbnail_url"),
        "video_id": c.get("video_id"),
        "primary_text": primary,
        "headline": headline,
        "asset_hash": _asset_hash(c),
        "raw": c,
    }


async def sync_creatives(account_id: str | None, db: Session) -> dict:
    """
    Pull all ads + creatives for the account and upsert into ad_creatives.
    Linking ad_id ↔ creative_id happens by looking up the ad's creative field.
    """
    creds = resolve(account_id=account_id, db=db)
    resolved_account = account_id or "default"

    ads = await meta_client.list_ads(creds=creds)
    creatives = await meta_client.list_creatives(creds=creds)

    creative_to_ad: dict[str, str] = {}
    for ad in ads:
        creative = (ad.get("creative") or {}).get("id")
        if creative:
            creative_to_ad.setdefault(creative, ad["id"])

    rows = [
        _normalize_creative(c, resolved_account, creative_to_ad.get(c["id"]))
        for c in creatives
    ]
    if not rows:
        return {"account_id": resolved_account, "creatives": 0, "ads": len(ads)}

    stmt = pg_insert(AdCreative).values(rows)
    update_cols = {
        c.name: c
        for c in stmt.excluded
        if c.name not in {"id", "account_id", "creative_id", "first_seen_at"}
    }
    update_cols["last_seen_at"] = datetime.now(timezone.utc)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_creative_account",
        set_=update_cols,
    )
    db.execute(stmt)
    db.commit()

    logger.info(
        f"Creative sync done account={resolved_account}: "
        f"{len(rows)} creatives, {len(ads)} ads"
    )
    return {"account_id": resolved_account, "creatives": len(rows), "ads": len(ads)}


def _audience_ids_from_targeting(targeting: dict | None) -> tuple[list[str], list[str]]:
    """Return (included_ids, excluded_ids) from an adset's targeting payload."""
    if not targeting:
        return [], []
    included = [
        a.get("id") for a in (targeting.get("custom_audiences") or [])
        if isinstance(a, dict) and a.get("id")
    ]
    excluded = [
        a.get("id") for a in (targeting.get("excluded_custom_audiences") or [])
        if isinstance(a, dict) and a.get("id")
    ]
    return included, excluded


async def sync_adset_audiences(account_id: str | None, db: Session) -> dict:
    """
    Walk adsets → custom_audiences (and excluded_custom_audiences) and upsert
    into adset_audiences. One adset can target multiple audiences.
    """
    creds = resolve(account_id=account_id, db=db)
    resolved_account = account_id or "default"

    adsets = await meta_client.list_adsets(creds=creds)
    rows: list[dict] = []
    now = datetime.now(timezone.utc)
    for a in adsets:
        adset_id = a.get("id")
        included, excluded = _audience_ids_from_targeting(a.get("targeting"))
        for aud_id in included:
            rows.append({
                "account_id": resolved_account,
                "adset_id": adset_id,
                "audience_id": aud_id,
                "relation": "included",
                "last_seen_at": now,
            })
        for aud_id in excluded:
            rows.append({
                "account_id": resolved_account,
                "adset_id": adset_id,
                "audience_id": aud_id,
                "relation": "excluded",
                "last_seen_at": now,
            })

    if not rows:
        return {"account_id": resolved_account, "adsets": len(adsets), "mappings": 0}

    stmt = pg_insert(AdsetAudience).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_adset_audience",
        set_={"last_seen_at": now},
    )
    db.execute(stmt)
    db.commit()
    logger.info(
        f"Adset→audience sync done account={resolved_account}: "
        f"{len(adsets)} adsets, {len(rows)} mappings"
    )
    return {"account_id": resolved_account, "adsets": len(adsets), "mappings": len(rows)}


async def run_nightly(account_id: str | None, db: Session, days_back: int = 3) -> dict:
    """
    Scheduler entrypoint. Re-pulls the last `days_back` days so attribution
    settlement (Meta updates conversion numbers for ~3 days) is captured.
    """
    until = date.today()
    since = until - timedelta(days=days_back)

    creatives = await sync_creatives(account_id, db)
    adset_audiences = await sync_adset_audiences(account_id, db)
    totals = await pull_insights(account_id, since, until, db, breakdowns=None)
    by_region = await pull_insights(account_id, since, until, db, breakdowns=["region"])

    return {
        "account_id": account_id or "default",
        "since": since.isoformat(),
        "until": until.isoformat(),
        "creatives": creatives,
        "adset_audiences": adset_audiences,
        "totals": totals,
        "by_region": by_region,
    }
