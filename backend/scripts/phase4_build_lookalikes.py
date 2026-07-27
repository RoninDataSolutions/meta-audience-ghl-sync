"""
Phase 4 — Build Lookalike Audiences (YogiSoul Playbook).

Reads scripts/out/phase3_audiences_<date>.json (or --map <path>) and creates:

  - YS — LAL 1% — All-Time Buyers — <date>

This script queries Meta for the source audience's approximate matched count
before creating. create_lookalike_audience is idempotent — re-runs will
return the existing LAL on duplicate (Meta error code 2654).

Run:
    docker exec -it ghl-sync-app python scripts/phase4_build_lookalikes.py
    docker exec -it ghl-sync-app python scripts/phase4_build_lookalikes.py --yes
    docker exec -it ghl-sync-app python scripts/phase4_build_lookalikes.py --map scripts/out/phase3_audiences_20260513.json
"""

import asyncio
import json
import sys
from pathlib import Path

import httpx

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

from clients.meta_client import (  # noqa: E402
    BASE_URL,
    _token,
    create_lookalike_audience,
    find_lookalike_for_source,
)
from services.credential_resolver import resolve  # noqa: E402
from database import SessionLocal  # noqa: E402


def parse_arg(flag: str, default: str | None = None) -> str | None:
    for i, a in enumerate(sys.argv):
        if a == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


async def fetch_audience_meta(audience_id: str, creds) -> dict:
    """Returns delivery status + approximate match-count bounds for a Custom Audience."""
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{BASE_URL}/{audience_id}",
            params={
                "access_token": _token(creds),
                # Meta v21 deprecated approximate_count → bounds
                "fields": (
                    "id,name,subtype,"
                    "approximate_count_lower_bound,approximate_count_upper_bound,"
                    "delivery_status,operation_status"
                ),
            },
        )
        resp.raise_for_status()
        return resp.json()


def latest_phase3_map() -> Path | None:
    """Find the newest phase3_audiences_*.json in out/."""
    out = out_dir()
    candidates = sorted(out.glob("phase3_audiences_*.json"), reverse=True)
    return candidates[0] if candidates else None


async def main() -> int:
    stamp = today_stamp()
    map_path = parse_arg("--map")
    map_file = Path(map_path) if map_path else latest_phase3_map()

    banner(
        "Phase 4 — Build Lookalike Audiences (1%, US)",
        f"Account: {YOGISOUL_ACCOUNT_ID}   ·   Source map: {map_file}",
    )

    if not map_file or not map_file.exists():
        print("❌ No Phase 3 audience map found. Run Phase 3 first or pass --map.")
        return 2

    with open(map_file, "r", encoding="utf-8") as f:
        audiences = json.load(f)

    buyer = audiences.get("buyers") or {}
    if not buyer.get("audience_id"):
        print("❌ Buyer audience missing from map — cannot build LAL.")
        return 2

    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)
        if not creds.has_meta():
            print("❌ Meta credentials missing for this account.")
            return 2

        # ── Fetch live status / approximate_count for the buyer source ────
        section("Inspecting source audience")

        try:
            meta = await fetch_audience_meta(buyer["audience_id"], creds)
            lo = meta.get("approximate_count_lower_bound")
            hi = meta.get("approximate_count_upper_bound")
            op_status = (meta.get("operation_status") or {}).get("description") or "—"
            delivery = (meta.get("delivery_status") or {}).get("description") or "—"
            if lo is None and hi is None:
                approx_str = "—  (still processing)"
            else:
                approx_str = f"{lo or '?'} – {hi or '?'}"
            print(f"   Buyers  id={buyer['audience_id']}")
            print(f"      approx_matched : {approx_str}")
            print(f"      operation      : {op_status}")
            print(f"      delivery       : {delivery}")
        except httpx.HTTPStatusError as e:
            print(f"   ❌ {e.response.status_code}: {e.response.text[:120]}")
            return 2

        # ── Plan ──────────────────────────────────────────────────────────
        section("Plan")
        plan: list[tuple[str, str, str]] = [(
            buyer["audience_id"],
            f"YS — LAL 1% — All-Time Buyers — {stamp}",
            "Primary prospecting seed (playbook §4.1)",
        )]
        for src, name, why in plan:
            print(f"   • Create LAL  '{name}'")
            print(f"     ↳ source = {src}   ({why})")

        if not confirm("\nCreate these Lookalike Audiences?"):
            print("Aborted — no Meta calls made.")
            return 1

        # ── Build LALs (idempotent — duplicate returns existing) ──────────
        results: dict[str, dict] = {}
        for src, name, why in plan:
            section(f"Building: {name}")
            # Check for existing first — cleaner output than relying on dup error
            existing = await find_lookalike_for_source(src, creds=creds)
            if existing:
                print(f"   ✓ already exists  id={existing['id']}  name='{existing.get('name')}'")
                results[src] = {"lookalike_id": existing["id"], "name": existing.get("name"), "status": "existing"}
                continue
            try:
                lal = await create_lookalike_audience(src, name, creds=creds)
                print(f"   ✓ created  id={lal['id']}")
                results[src] = {"lookalike_id": lal["id"], "name": lal["name"], "status": "created"}
            except Exception as e:
                print(f"   ❌ {e}")
                results[src] = {"error": str(e), "name": name}

        # ── Persist for the master saved-audience step ────────────────────
        out_path = out_dir() / f"phase4_lookalikes_{stamp}.json"
        payload = {
            "stamp": stamp,
            "source_map": str(map_file),
            "lookalikes": results,
        }
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

        section("Done")
        print(f"   Lookalike map → {out_path}")
        print(f"\n   Note: Meta takes 1–6h to fully populate a new Lookalike before it")
        print(f"   can be used in an ad set. Don't ship Campaign 1 (Phase 7) until")
        print(f"   delivery_status reads 'audience_ready'.\n")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
