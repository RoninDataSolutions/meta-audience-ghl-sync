"""
Phase 3 — Upload CSVs to Meta as Custom Audiences (YogiSoul Playbook).

Reads the 3 CSVs produced by Phase 1, hashes PII via services.hasher, creates
Custom Audiences in Meta, and uploads users in 10k batches.

Audience naming follows the playbook:
  - YS — All-Time Buyers — <YYYYMMDD>
  - YS — GHL DM Converted — <YYYYMMDD>
  - [EXCLUDE] GHL DM NoBuy — <YYYYMMDD>

Records the resulting audience IDs to scripts/out/phase3_audiences_<date>.json
so Phase 4 can pick them up automatically.

Run:
    docker exec -it ghl-sync-app python scripts/phase3_upload_audiences.py
    docker exec -it ghl-sync-app python scripts/phase3_upload_audiences.py --yes

Override CSV input dir:
    --in-dir /path/to/csvs           (default: scripts/out)
    --date YYYYMMDD                  (default: today UTC)
"""

import asyncio
import csv
import json
import sys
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

import hashlib  # noqa: E402
import re  # noqa: E402

from clients.meta_client import create_custom_audience, upload_users  # noqa: E402
from services.credential_resolver import resolve  # noqa: E402
from database import SessionLocal  # noqa: E402


def _sha256(s: str) -> str:
    return hashlib.sha256(s.lower().strip().encode("utf-8")).hexdigest()


def hash_email(v: str | None) -> str:
    return _sha256(v) if v and v.strip() else ""


def hash_phone(v: str | None) -> str:
    """Meta spec: digits only with country code, NO leading '+', then SHA-256."""
    if not v or not v.strip():
        return ""
    digits = re.sub(r"\D", "", v.strip())
    if len(digits) == 10:
        digits = "1" + digits  # assume US if missing country code
    return _sha256(digits) if digits else ""


def hash_field(v: str | None) -> str:
    return _sha256(v) if v and v.strip() else ""


def hash_country(v: str | None) -> str:
    """Meta spec: 2-letter ISO code, lowercase, SHA-256."""
    if not v or not v.strip():
        return _sha256("us")
    c = re.sub(r"[^A-Za-z]", "", v).lower()[:2]
    return _sha256(c or "us")


# Plain prospecting audience — no LOOKALIKE_VALUE needed.
# We create with is_value_based=False below, so a constant value would just
# get every row rejected by Meta.
META_SCHEMA = ["EMAIL", "PHONE", "FN", "LN", "CT", "ST", "ZIP", "COUNTRY"]


def parse_arg(flag: str, default: str | None = None) -> str | None:
    for i, a in enumerate(sys.argv):
        if a == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def hash_rows(csv_path: Path) -> list[list[str]]:
    rows: list[list[str]] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            rows.append([
                hash_email(r.get("Email")),
                hash_phone(r.get("Phone")),
                hash_field(r.get("First Name")),
                hash_field(r.get("Last Name")),
                hash_field(r.get("City")),
                hash_field(r.get("State")),
                hash_field(r.get("Zip")),
                hash_country(r.get("Country")),
            ])
    return rows


def coverage(rows: list[list[str]]) -> dict[str, int]:
    keys = ["EMAIL", "PHONE", "FN", "LN", "CT", "ST", "ZIP"]
    out = {k: 0 for k in keys}
    for r in rows:
        for i, k in enumerate(keys):
            if r[i]:
                out[k] += 1
    return out


def pct(n: int, total: int) -> str:
    return f"{(100 * n / total):.0f}%" if total else "—"


async def main() -> int:
    stamp = parse_arg("--date") or today_stamp()
    in_dir = Path(parse_arg("--in-dir") or out_dir())

    files = {
        "buyers": (
            in_dir / f"yogisoul_all_buyers_{stamp}.csv",
            f"YS — All-Time Buyers — {stamp}",
            "GHL contacts with LTV > 0 — primary LAL seed",
        ),
    }

    banner(
        "Phase 3 — Upload to Meta as Custom Audiences",
        f"Account: {YOGISOUL_ACCOUNT_ID}   ·   Input: {in_dir}",
    )

    # ── Pre-flight: file existence + row counts ────────────────────────────
    section("Pre-flight")
    plan: list[tuple[str, Path, str, str, list[list[str]]]] = []
    missing = []
    for key, (path, name, desc) in files.items():
        if not path.exists():
            print(f"   ❌ {path.name}  (not found)")
            missing.append(path)
            continue
        rows = hash_rows(path)
        cov = coverage(rows)
        total = len(rows)
        print(f"   ✓ {path.name}  →  {name}")
        print(f"      {total} rows  ·  email {pct(cov['EMAIL'], total)}  ·  phone {pct(cov['PHONE'], total)}  ·  name {pct(cov['FN'], total)}/{pct(cov['LN'], total)}  ·  zip {pct(cov['ZIP'], total)}")
        if rows:
            # Show field types of first row so we can spot bad encoding fast
            sample = rows[0]
            for label, val in zip(META_SCHEMA, sample):
                shown = (val[:12] + "…") if val and len(val) > 12 else (val or "(empty)")
                print(f"        {label:<8} {shown}")
        plan.append((key, path, name, desc, rows))

    if missing:
        print(f"\n   Run Phase 1 first to generate the missing CSV(s).")
        return 2
    if not plan:
        print("   Nothing to upload.")
        return 0

    section("This will")
    for key, _path, name, _desc, rows in plan:
        print(f"   • Create or use Custom Audience  '{name}'  and upload {len(rows)} hashed rows")

    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)
        if not creds.has_meta():
            print("\n❌ Meta credentials missing for this account.")
            return 2

        if not confirm("\nProceed with upload?"):
            print("Aborted — no Meta calls made.")
            return 1

        results: dict[str, dict] = {}
        for key, _path, name, desc, rows in plan:
            section(f"Uploading: {name}")
            try:
                aud = await create_custom_audience(name, desc, creds=creds, is_value_based=False)
                aud_id = aud["id"]
                print(f"   audience_id = {aud_id}")
                summary = await upload_users(aud_id, META_SCHEMA, rows, creds=creds)
                print(f"   received={summary['num_received']}  invalid={summary['num_invalid']}")
                results[key] = {
                    "audience_id": aud_id,
                    "name": name,
                    "rows_sent": len(rows),
                    "num_received": summary["num_received"],
                    "num_invalid": summary["num_invalid"],
                }
            except Exception as e:
                print(f"   ❌ {e}")
                results[key] = {"error": str(e), "name": name}

        # ── Persist audience IDs for Phase 4 ───────────────────────────────
        out_path = out_dir() / f"phase3_audiences_{stamp}.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)

        section("Done")
        print(f"   Audience map → {out_path}")
        print("   Phase 4 will look for this file automatically.\n")
        print("   Meta takes 24–48h to fully match profiles. Re-check match rate in Ads Manager.")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
