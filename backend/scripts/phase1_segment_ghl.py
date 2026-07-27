"""
Phase 1 — GHL Data Segmentation (YogiSoul Playbook).

GHL-only. No Stripe. Buyer signal is the GHL `contact.ltv` custom field
(auto-resolved by fieldKey). Whatever value is in that field is what we trust.

Writes 1 CSV ready for Meta Custom Audience upload:

  - yogisoul_all_buyers_<date>.csv       (LTV > 0)

The DM exclusion list is NOT exported as a CSV — IG-DM contacts in GHL
have no email/phone (just an IG handle), so a hashed-PII upload to Meta
would match almost none of them. Use Meta's native "people who messaged
your Instagram account" custom audience instead (built in Ads Manager UI).
This script prints DM stats and the exact UI steps at the end.

CSV columns:
  Email, Phone (E.164), First Name, Last Name, City, State, Zip, Country

Run inside the container:
    docker exec -it ghl-meta-sync python scripts/phase1_segment_ghl.py
    docker exec -it ghl-meta-sync python scripts/phase1_segment_ghl.py --yes
"""

import asyncio
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

from playbook_common import (
    YOGISOUL_ACCOUNT_ID,
    banner,
    bootstrap_path,
    confirm,
    out_dir,
    section,
    today_stamp,
)

bootstrap_path()

from database import SessionLocal  # noqa: E402
from clients.ghl_client import (  # noqa: E402
    fetch_conversations,
    get_all_contacts,
    get_custom_fields,
)
from services.credential_resolver import resolve  # noqa: E402
from services.geographic_breakdown import _extract_contact_ltv  # noqa: E402


CSV_COLS = ["Email", "Phone", "First Name", "Last Name", "City", "State", "Zip", "Country"]
DM_CHANNELS = {"TYPE_INSTAGRAM", "TYPE_FACEBOOK", "TYPE_WHATSAPP"}
# 10-year lookback covers "all-time" for the playbook
LOOKBACK_DAYS = 3650
MAX_CONVS = 20_000


def normalize_phone(raw: str | None) -> str:
    """Best-effort E.164 (+1XXXXXXXXXX). Empty string if unparseable."""
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    if len(digits) >= 7:
        return f"+{digits}"
    return ""


def row_for(c: dict) -> dict:
    return {
        "Email": (c.get("email") or "").strip().lower(),
        "Phone": normalize_phone(c.get("phone")),
        "First Name": (c.get("firstName") or "").strip(),
        "Last Name": (c.get("lastName") or "").strip(),
        "City": (c.get("city") or "").strip(),
        "State": (c.get("state") or "").strip(),
        "Zip": (c.get("postalCode") or "").strip(),
        "Country": (c.get("country") or "US").strip() or "US",
    }


def write_csv(path: Path, contacts: list[dict]) -> int:
    rows = [row_for(c) for c in contacts]
    # Drop rows with no email AND no phone — Meta needs at least one to match
    rows = [r for r in rows if r["Email"] or r["Phone"]]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def field_completeness(contacts: list[dict]) -> dict[str, int]:
    counts = defaultdict(int)
    for c in contacts:
        if (c.get("email") or "").strip():
            counts["email"] += 1
        if (c.get("phone") or "").strip():
            counts["phone"] += 1
        if (c.get("firstName") or "").strip():
            counts["first_name"] += 1
        if (c.get("lastName") or "").strip():
            counts["last_name"] += 1
        if (c.get("city") or "").strip():
            counts["city"] += 1
        if (c.get("state") or "").strip():
            counts["state"] += 1
        if (c.get("postalCode") or "").strip():
            counts["zip"] += 1
    return dict(counts)


def pct(n: int, total: int) -> str:
    return f"{(100 * n / total):.0f}%" if total else "—"


async def main() -> int:
    banner(
        "Phase 1 — GHL Data Segmentation (GHL-only)",
        f"Account: {YOGISOUL_ACCOUNT_ID}   ·   Output: {out_dir()}",
    )

    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)
        if not creds.has_ghl():
            print("❌ GHL credentials missing for this account. Aborting.")
            return 2

        section("Fetching GHL contacts (all)")
        contacts = await get_all_contacts(creds=creds)
        by_id = {c["id"]: c for c in contacts if c.get("id")}
        print(f"   {len(by_id):>6} unique contacts")

        section("Resolving GHL 'contact.ltv' custom field")
        custom_fields = await get_custom_fields(creds=creds)
        ltv_field = next((f for f in custom_fields if f.get("fieldKey") == "contact.ltv"), None)
        if not ltv_field:
            available = [f.get("fieldKey") for f in custom_fields]
            print(f"   ❌ Custom field 'contact.ltv' not found.")
            print(f"      Available fieldKeys: {available}")
            return 2
        ltv_field_uuid = ltv_field["id"]
        print(f"   field name : {ltv_field.get('name') or '(unnamed)'}")
        print(f"   field uuid : {ltv_field_uuid}")

        # ── Buyers: LTV > 0 ────────────────────────────────────────────────
        paying_contact_ids: set[str] = set()
        total_ltv = 0.0
        for cid, c in by_id.items():
            v = _extract_contact_ltv(c, ltv_field_uuid)
            if v > 0:
                paying_contact_ids.add(cid)
                total_ltv += v
        print(f"\n   {len(paying_contact_ids):>6} contacts with LTV > 0")
        print(f"   ${total_ltv:>9,.2f} total LTV across all buyers")

        section(f"Fetching GHL conversations (last {LOOKBACK_DAYS}d, presale channels)")
        convs = await fetch_conversations(
            days=LOOKBACK_DAYS, max_count=MAX_CONVS, creds=creds,
        )
        dm_contact_ids: set[str] = set()
        channel_counts: dict[str, int] = defaultdict(int)
        for conv in convs:
            ch = conv.get("lastMessageType")
            if ch in DM_CHANNELS:
                channel_counts[ch] += 1
                cid = conv.get("contactId")
                if cid:
                    dm_contact_ids.add(cid)
        print(f"   {len(convs):>6} pre-sale conversations matched")
        for ch, n in sorted(channel_counts.items(), key=lambda x: -x[1]):
            print(f"     {ch:<18} {n}")
        print(f"   {len(dm_contact_ids):>6} unique contacts with a DM thread")

        # ── Segment ────────────────────────────────────────────────────────
        buyer_contacts = [by_id[i] for i in paying_contact_ids if i in by_id]
        dm_nobuy_count = len(dm_contact_ids - paying_contact_ids)
        dm_that_bought = len(dm_contact_ids & paying_contact_ids)

        section("Preview")
        print(f"   All-Time Buyers (LTV>0)    : {len(buyer_contacts)}       ← will be uploaded")
        print(f"   DM threads (FB/IG/WA)      : {len(dm_contact_ids)}")
        print(f"   DM No-Buy                  : {dm_nobuy_count}       ← Meta-native audience (see end)")
        print(f"   (for reference) DM ∩ buyers: {dm_that_bought}")

        section("Field completeness (Buyers — drives Meta match rate)")
        if buyer_contacts:
            comp = field_completeness(buyer_contacts)
            total = len(buyer_contacts)
            parts = [
                f"email {comp.get('email', 0)} ({pct(comp.get('email', 0), total)})",
                f"phone {comp.get('phone', 0)} ({pct(comp.get('phone', 0), total)})",
                f"name {comp.get('first_name', 0)} / {comp.get('last_name', 0)}",
                f"zip {comp.get('zip', 0)}",
                f"state {comp.get('state', 0)}",
            ]
            print(f"   Buyers   {' · '.join(parts)}")

        out = out_dir()
        stamp = today_stamp()
        buyer_path = out / f"yogisoul_all_buyers_{stamp}.csv"

        section("File to be written")
        print(f"   {buyer_path}")

        if not confirm("\nWrite the Buyers CSV?"):
            print("Aborted — nothing written.")
            return 1

        section("Writing CSV")
        n_b = write_csv(buyer_path, buyer_contacts)
        print(f"   buyers      {n_b:>5} rows → {buyer_path.name}")

        section("Next steps")
        print(f"   1. Upload Buyers CSV to Meta:")
        print(f"      docker exec -it ghl-meta-sync python scripts/phase3_upload_audiences.py\n")
        print(f"   2. Build IG-DM exclusion audience in Meta UI (playbook §3.4):")
        print(f"      Ads Manager → Audiences → Create Audience → Custom Audience")
        print(f"      → Meta Sources → Instagram Account")
        print(f"      → 'People who sent a message to your Instagram account'")
        print(f"      → Last 365 days  →  Name: 'YS — IG DMs Last 365 Days'\n")
        print(f"   This covers your ~{dm_nobuy_count} non-buyer DM contacts without needing")
        print(f"   email/phone (they're matched via IG account ID directly).\n")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
