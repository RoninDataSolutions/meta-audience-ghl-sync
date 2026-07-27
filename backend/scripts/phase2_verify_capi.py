"""
Phase 2 — CAPI Setup Verification (YogiSoul Playbook).

Two passes over the most recent N MatchedConversion records:

  1. Diagnostic        Check each stored event for required CAPI fields
                       (fbc, em, ph, fn, ln, st, zp, event_id, value, currency).
                       Report aggregate field-presence rates — these correspond
                       to Event Match Quality inputs.

  2. Dry-run rebuild   For each record, refetch the GHL contact + Stripe data
                       and rebuild what build_capi_event() would produce TODAY.
                       Diff vs what was actually sent. Catches silent
                       regressions in attribution extraction.

Read-only — nothing is sent to Meta.

Run:
    docker exec -it ghl-sync-app python scripts/phase2_verify_capi.py
    docker exec -it ghl-sync-app python scripts/phase2_verify_capi.py --yes --limit 50
"""

import asyncio
import sys
from collections import Counter
from datetime import datetime

from playbook_common import (
    YOGISOUL_ACCOUNT_ID,
    banner,
    bootstrap_path,
    confirm,
    section,
)

bootstrap_path()

from database import SessionLocal  # noqa: E402
from models import MatchedConversion  # noqa: E402
from clients.ghl_client import get_all_contacts  # noqa: E402
from services.conversion_tracker import build_capi_event, extract_ghl_attribution  # noqa: E402
from services.credential_resolver import resolve  # noqa: E402


REQUIRED_USER_FIELDS = ["em", "ph", "fn", "ln", "ct", "st", "zp", "country", "fbc", "fbp"]
EMQ_THRESHOLD = 6.0  # Playbook target

DEFAULT_LIMIT = 30


def parse_limit() -> int:
    for i, a in enumerate(sys.argv):
        if a == "--limit" and i + 1 < len(sys.argv):
            try:
                return max(1, int(sys.argv[i + 1]))
            except ValueError:
                return DEFAULT_LIMIT
    return DEFAULT_LIMIT


def extract_user_data_from_response(record: MatchedConversion) -> dict:
    """
    The actual sent event isn't fully stored — we have capi_response (Meta's
    ack) and the per-record fields we hashed. Reconstruct presence using the
    record columns: ghl_* fields are the raw values that fed the event.
    """
    present: dict[str, bool] = {}
    present["em"] = bool(record.ghl_email or record.stripe_email)
    present["ph"] = bool(record.ghl_phone or record.stripe_phone)
    present["fn"] = bool(record.ghl_name) or bool(record.stripe_name)
    present["ln"] = bool(record.ghl_name and " " in (record.ghl_name or "")) or bool(
        record.stripe_name and " " in (record.stripe_name or "")
    )
    present["fbc"] = bool(record.ghl_fbclid)
    present["fbp"] = bool(record.ghl_fbp)
    present["event_id"] = bool(record.capi_event_id)
    present["value"] = record.amount_cents and record.amount_cents > 0
    return present


def status_glyph(b: bool) -> str:
    return "✓" if b else "·"


async def main() -> int:
    limit = parse_limit()
    banner(
        "Phase 2 — CAPI Setup Verification",
        f"Account: {YOGISOUL_ACCOUNT_ID}   ·   Inspecting last {limit} MatchedConversion records",
    )

    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)

        section("Credential check")
        st = creds.status()
        print(f"   meta       : {status_glyph(st['meta'])}")
        print(f"   ghl        : {status_glyph(st['ghl'])}")
        print(f"   capi       : {status_glyph(st['capi'])}")
        print(f"   stripe     : {status_glyph(st['stripe'])}")
        if not st["capi"]:
            print("\n⚠  CAPI credentials missing — events are not being sent. "
                  "Configure META_CAPI_DATASET_ID + META_CAPI_ACCESS_TOKEN.")

        # ── Pull recent conversions ─────────────────────────────────────────
        records: list[MatchedConversion] = (
            db.query(MatchedConversion)
            .order_by(MatchedConversion.created_at.desc())
            .limit(limit)
            .all()
        )

        section(f"Recent CAPI events ({len(records)} found)")
        if not records:
            print("   No MatchedConversion records — nothing to verify.")
            return 0

        status_counts = Counter(r.capi_status for r in records)
        match_counts = Counter((r.match_method or "unknown") for r in records)
        print(f"   Status   : {dict(status_counts)}")
        print(f"   Match    : {dict(match_counts)}")

        sent = [r for r in records if r.capi_status == "sent"]
        failed = [r for r in records if r.capi_status == "failed"]
        skipped = [r for r in records if r.capi_status == "skipped"]
        print(f"   Sent     : {len(sent)}   Failed: {len(failed)}   Skipped: {len(skipped)}")

        # ── PASS 1: Diagnostic ──────────────────────────────────────────────
        section("Pass 1 — Diagnostic (field presence across stored events)")
        per_field_present = Counter()
        for r in records:
            present = extract_user_data_from_response(r)
            for k, v in present.items():
                if v:
                    per_field_present[k] += 1

        total = len(records)
        print(f"   field      present   rate")
        for k in ["em", "ph", "fn", "ln", "fbc", "fbp", "event_id", "value"]:
            n = per_field_present.get(k, 0)
            rate = (100 * n / total) if total else 0
            warn = "  ← low" if k in ("em", "ph", "fbc") and rate < 60 else ""
            print(f"   {k:<10} {n:>5}/{total:<3} {rate:5.0f}%{warn}")

        # ── Heuristic EMQ-input estimate ────────────────────────────────────
        section("EMQ-input estimate")
        # Crude proxy: average # of identifying fields per event (em, ph, fn, ln, ct, st, zp, fbc)
        idf_count = 0
        for r in records:
            present = extract_user_data_from_response(r)
            # st/zp/ct not in record — approximate
            idf_count += sum(1 for k in ("em", "ph", "fn", "ln", "fbc") if present.get(k))
        avg = idf_count / total if total else 0
        print(f"   Avg identifying fields per event: {avg:.2f} / 5")
        print(f"   Playbook target: EMQ ≥ {EMQ_THRESHOLD} in Events Manager.")
        print("   Note: this is a heuristic. Always confirm via Meta Events Manager.")

        if not confirm("\nRun Pass 2 — dry-run rebuild against current code?"):
            print("Skipped Pass 2.")
            return 0

        # ── PASS 2: Dry-run rebuild ─────────────────────────────────────────
        section("Pass 2 — Dry-run rebuild (no sends)")
        print("   Fetching live GHL contacts to re-resolve attribution …")
        ghl_contacts = await get_all_contacts(creds=creds)
        ghl_by_id = {c["id"]: c for c in ghl_contacts if c.get("id")}

        diffs: list[dict] = []
        for r in records[:limit]:
            ghl_contact = ghl_by_id.get(r.ghl_contact_id or "") or {}
            attribution = extract_ghl_attribution(ghl_contact) if ghl_contact else {}

            # Build a synthetic stripe_data matching _extract_stripe_data shape
            stripe_data = {
                "session_id": r.stripe_session_id,
                "customer_id": r.stripe_customer_id,
                "email": (r.stripe_email or "").lower(),
                "phone": r.stripe_phone or "",
                "name": r.stripe_name or "",
                "amount_cents": r.amount_cents,
                "currency": r.currency or "usd",
                "created_at": r.stripe_created_at or datetime.utcnow(),
            }
            try:
                rebuilt, _new_event_id = build_capi_event(stripe_data, attribution, creds=creds)
            except Exception as e:
                diffs.append({
                    "event_id": r.capi_event_id,
                    "error": str(e),
                })
                continue

            user_data = rebuilt.get("user_data", {})
            row = {
                "event_id": r.capi_event_id,
                "sent_status": r.capi_status,
                "now_has_em": "em" in user_data,
                "now_has_ph": "ph" in user_data,
                "now_has_fbc": "fbc" in user_data,
                "now_has_st": "st" in user_data,
                "now_has_zp": "zp" in user_data,
                "had_fbc": bool(r.ghl_fbclid),
            }
            # Flag regression: was sent with fbc, but rebuild wouldn't include it
            row["fbc_regression"] = row["had_fbc"] and not row["now_has_fbc"]
            diffs.append(row)

        # Aggregate
        regressions = [d for d in diffs if d.get("fbc_regression")]
        errors = [d for d in diffs if d.get("error")]
        rebuild_with_em = sum(1 for d in diffs if d.get("now_has_em"))
        rebuild_with_ph = sum(1 for d in diffs if d.get("now_has_ph"))
        rebuild_with_fbc = sum(1 for d in diffs if d.get("now_has_fbc"))
        rebuild_with_geo = sum(1 for d in diffs if d.get("now_has_st") and d.get("now_has_zp"))

        print(f"\n   If rebuilt today, events would include:")
        print(f"     em            {rebuild_with_em:>3}/{len(diffs)}")
        print(f"     ph            {rebuild_with_ph:>3}/{len(diffs)}")
        print(f"     fbc           {rebuild_with_fbc:>3}/{len(diffs)}")
        print(f"     st + zp       {rebuild_with_geo:>3}/{len(diffs)}")
        if regressions:
            print(f"\n⚠  {len(regressions)} events lost fbc in rebuild (attribution drift).")
            for d in regressions[:5]:
                print(f"     - {d['event_id']}")
        if errors:
            print(f"\n⚠  {len(errors)} events errored during rebuild.")
            for d in errors[:5]:
                print(f"     - {d['event_id']}: {d['error']}")

        section("Recommendations")
        # Targeted recommendations based on the diagnostic numbers
        recs: list[str] = []
        if per_field_present.get("fbc", 0) / max(total, 1) < 0.4:
            recs.append("• fbc present on <40% of events — verify utmFbclid is being captured at booking time.")
        if per_field_present.get("em", 0) / max(total, 1) < 0.9:
            recs.append("• em missing on >10% of events — ensure email fallback is always sent.")
        if per_field_present.get("ph", 0) / max(total, 1) < 0.7:
            recs.append("• ph present on <70% — Meta uses phone as identity fallback when fbc expires.")
        if status_counts.get("failed", 0):
            recs.append(f"• {status_counts['failed']} failed events in last {total} — check capi_error column.")
        if status_counts.get("skipped", 0):
            recs.append(f"• {status_counts['skipped']} skipped — CAPI credentials missing for that account.")
        if not recs:
            recs.append("• Field coverage looks healthy. Verify EMQ ≥ 6.0 in Events Manager before launch.")
        for r in recs:
            print(f"   {r}")

        print()
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
