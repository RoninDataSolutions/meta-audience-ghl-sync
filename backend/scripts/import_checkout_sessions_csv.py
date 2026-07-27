"""
Import Stripe Checkout Sessions from CSV (handles $0 free-class orders that
PaymentIntent.list misses) and run CAPI backfill on the result.

Expected CSV columns (Stripe export format):
    id, Created (UTC), Payment Link ID, Livemode, Amount, Currency,
    Customer, Customer Email, Status

Usage:
    docker exec -w /app ghl-meta-sync python -m scripts.import_checkout_sessions_csv \\
        /app/data/checkout_sessions.csv [--dry-run] [--no-capi]

Idempotent: re-running skips rows where stripe_payment_id already exists.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from clients.ghl_client import get_all_contacts
from database import SessionLocal
from models import StripeTransaction
from services.identity_resolver import match_stripe_to_ghl
from services.transaction_sync import recompute_all_ltv, run_capi_backfill

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def _parse_amount_to_cents(raw: str) -> int:
    if not raw or not raw.strip():
        return 0
    try:
        return int(round(float(raw) * 100))
    except ValueError:
        return 0


def _parse_created(raw: str) -> datetime:
    """Stripe CSV format: '2026-05-19 19:20' (UTC, no seconds, no tz)."""
    raw = raw.strip()
    fmts = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")
    for fmt in fmts:
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"Could not parse 'Created (UTC)' value: {raw!r}")


async def import_csv(csv_path: Path, dry_run: bool = False) -> dict:
    db = SessionLocal()
    try:
        contacts = await get_all_contacts()
        logger.info(f"Loaded {len(contacts)} GHL contacts for matching")

        with csv_path.open() as f:
            rows = list(csv.DictReader(f))

        stats = {
            "total": len(rows),
            "new": 0,
            "matched": 0,
            "unmatched": 0,
            "duplicate": 0,
            "skipped_incomplete": 0,
            "errors": 0,
        }

        for row in rows:
            session_id = (row.get("id") or "").strip()
            email = (row.get("Customer Email") or "").strip().lower()
            status_raw = (row.get("Status") or "").strip().lower()

            if not session_id or not email:
                stats["skipped_incomplete"] += 1
                continue

            # Only import completed sessions — open/expired/canceled aren't conversions.
            if status_raw != "complete":
                stats["skipped_incomplete"] += 1
                continue

            existing = db.query(StripeTransaction).filter_by(
                stripe_payment_id=session_id
            ).first()
            if existing:
                stats["duplicate"] += 1
                continue

            try:
                amount_cents = _parse_amount_to_cents(row.get("Amount", ""))
                created_at = _parse_created(row.get("Created (UTC)", ""))
                currency = (row.get("Currency") or "usd").strip().lower()
            except Exception as e:
                logger.warning(f"Row {session_id}: parse error {e}")
                stats["errors"] += 1
                continue

            match_result = await match_stripe_to_ghl(
                {"customer_id": None, "email": email, "phone": "", "name": ""},
                contacts,
                db,
            )
            ghl_contact = match_result["ghl_contact"]

            txn = StripeTransaction(
                stripe_payment_id=session_id,
                stripe_session_id=session_id,
                customer_email=email,
                amount_cents=amount_cents,
                currency=currency,
                status="succeeded",  # 'complete' checkout session = succeeded for our purposes
                stripe_created_at=created_at,
                ghl_contact_id=ghl_contact.get("id") if ghl_contact else None,
                match_method=match_result.get("match_method"),
                match_status="matched" if ghl_contact else "unmatched",
            )

            if dry_run:
                stats["new"] += 1
                stats["matched"] += 1 if ghl_contact else 0
                stats["unmatched"] += 0 if ghl_contact else 1
                continue

            db.add(txn)
            try:
                db.commit()
                stats["new"] += 1
                if ghl_contact:
                    stats["matched"] += 1
                else:
                    stats["unmatched"] += 1
            except Exception as e:
                db.rollback()
                logger.warning(f"Insert failed for {session_id}: {e}")
                stats["errors"] += 1

        return stats
    finally:
        db.close()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--dry-run", action="store_true",
                        help="Match + count without writing")
    parser.add_argument("--no-capi", action="store_true",
                        help="Skip the CAPI backfill step")
    parser.add_argument("--capi-dry-run", action="store_true",
                        help="Run CAPI backfill in dry-run mode")
    parser.add_argument("--days-back", type=int, default=90,
                        help="CAPI backfill window (Meta hard limit ~90)")
    args = parser.parse_args()

    if not args.csv_path.exists():
        logger.error(f"CSV not found: {args.csv_path}")
        sys.exit(1)

    logger.info(f"=== Importing {args.csv_path}{' (DRY RUN)' if args.dry_run else ''} ===")
    import_stats = await import_csv(args.csv_path, dry_run=args.dry_run)
    logger.info(f"Import stats: {import_stats}")

    if args.dry_run:
        logger.info("Dry run complete — no rows written, skipping LTV/CAPI.")
        return

    logger.info("=== Recomputing LTV ===")
    db = SessionLocal()
    try:
        ltv_count = await recompute_all_ltv(db)
        logger.info(f"LTV recomputed for {ltv_count} contacts")
    finally:
        db.close()

    if args.no_capi:
        logger.info("--no-capi set, skipping CAPI backfill.")
        return

    logger.info(f"=== Running CAPI backfill (dry_run={args.capi_dry_run}, "
                f"days_back={args.days_back}) ===")
    db = SessionLocal()
    try:
        capi_stats = await run_capi_backfill(
            db,
            days_back=args.days_back,
            limit=1000,
            dry_run=args.capi_dry_run,
            retry_failed=True,
        )
        logger.info(f"CAPI stats: {capi_stats}")
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
