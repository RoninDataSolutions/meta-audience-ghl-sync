"""
One-off: read docs/checkout_sessions.csv, look up each Customer Email
in GHL, and inspect attribution / fbclid for each.

Usage:
    python -m scripts.lookup_csv_fbclid <csv_path> [--raw]
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

from clients.ghl_client import get_all_contacts, get_contact_detail
from services.conversion_tracker import extract_ghl_attribution


def _scan_for_fbclid(obj, path="") -> list[tuple[str, str]]:
    """Walk a contact dict looking for any key with 'fbclid' or 'fbc' in it."""
    hits: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            new_path = f"{path}.{k}" if path else k
            kl = str(k).lower()
            if "fbclid" in kl or kl in ("fbc", "fbp", "_fbp", "_fbc"):
                hits.append((new_path, str(v)[:120]))
            hits.extend(_scan_for_fbclid(v, new_path))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_scan_for_fbclid(v, f"{path}[{i}]"))
    return hits


async def main(csv_path: Path, raw: bool) -> None:
    contacts = await get_all_contacts()
    by_email = {
        (c.get("email") or "").strip().lower(): c
        for c in contacts
        if c.get("email")
    }

    with csv_path.open() as f:
        rows = list(csv.DictReader(f))

    seen: dict[str, dict] = {}
    for r in rows:
        e = (r.get("Customer Email") or "").strip().lower()
        if not e:
            continue
        seen.setdefault(e, r)

    for email in sorted(seen):
        c = by_email.get(email)
        if not c:
            print(f"\n=== {email}  ⚠️  NOT in GHL ===")
            continue
        # Hit detail endpoint for full attributions array + custom fields
        detail = await get_contact_detail(c["id"]) or c
        attr = extract_ghl_attribution(detail)
        hits = _scan_for_fbclid(detail)
        name = f"{detail.get('firstName', '')} {detail.get('lastName', '')}".strip()
        print(f"\n=== {email}  ({name})  id={c['id']} ===")
        print(f"  extract_ghl_attribution -> fbclid={attr.get('fbclid')!r} "
              f"fbp={attr.get('fbp')!r} utm_source={attr.get('utm_source')!r}")
        if hits:
            print("  raw fbclid/fbc/fbp keys found:")
            for path, val in hits:
                print(f"    {path} = {val}")
        else:
            print("  no fbclid/fbc/fbp keys anywhere in contact record")
        attrs = detail.get("attributions") or detail.get("attributionSource") or []
        if isinstance(attrs, dict):
            attrs = [attrs]
        print(f"  attributions[] count: {len(attrs) if isinstance(attrs, list) else 'n/a'}")
        if raw and attrs:
            print("  attributions raw:")
            print(json.dumps(attrs, indent=2, default=str)[:2000])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("csv_path", type=Path, nargs="?",
                   default=Path("/tmp/checkout_sessions.csv"))
    p.add_argument("--raw", action="store_true",
                   help="Dump raw attributions array")
    args = p.parse_args()
    if not args.csv_path.exists():
        print(f"CSV not found: {args.csv_path}", file=sys.stderr)
        sys.exit(1)
    asyncio.run(main(args.csv_path, args.raw))
