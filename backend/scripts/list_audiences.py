"""
List all Custom + Saved + Lookalike audiences on the YogiSoul ad account
with their IDs. Useful for grabbing IDs for Phase 7 flags.

    docker exec -it ghl-meta-sync python scripts/list_audiences.py
    docker exec -it ghl-meta-sync python scripts/list_audiences.py --filter Master
"""

import asyncio
import sys

import httpx

from playbook_common import YOGISOUL_ACCOUNT_ID, bootstrap_path

bootstrap_path()

from clients.meta_client import BASE_URL, _ad_account, _token  # noqa: E402
from services.credential_resolver import resolve  # noqa: E402
from database import SessionLocal  # noqa: E402


def parse_arg(flag: str) -> str | None:
    for i, a in enumerate(sys.argv):
        if a == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return None


async def list_custom(creds) -> list[dict]:
    acct = _ad_account(creds)
    out: list[dict] = []
    after: str | None = None
    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            params = {
                "access_token": _token(creds),
                "fields": "id,name,subtype,approximate_count_lower_bound,approximate_count_upper_bound,delivery_status",
                "limit": 200,
            }
            if after:
                params["after"] = after
            resp = await client.get(f"{BASE_URL}/{acct}/customaudiences", params=params)
            resp.raise_for_status()
            body = resp.json()
            out.extend(body.get("data", []))
            after = (body.get("paging", {}).get("cursors") or {}).get("after")
            if not after or not body.get("data"):
                break
    return out


async def list_saved(creds) -> list[dict]:
    acct = _ad_account(creds)
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{BASE_URL}/{acct}/saved_audiences",
            params={
                "access_token": _token(creds),
                "fields": "id,name,approximate_count_lower_bound,approximate_count_upper_bound",
                "limit": 200,
            },
        )
        resp.raise_for_status()
        return resp.json().get("data", [])


def fmt_count(a: dict) -> str:
    lo = a.get("approximate_count_lower_bound")
    hi = a.get("approximate_count_upper_bound")
    if lo is None and hi is None:
        return "—"
    return f"{lo or '?'}–{hi or '?'}"


def fmt_status(a: dict) -> str:
    return (a.get("delivery_status") or {}).get("description") or "—"


async def main() -> int:
    needle = parse_arg("--filter")
    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)
        if not creds.has_meta():
            print("❌ Meta credentials missing.")
            return 2

        print(f"\n══ Ad account {_ad_account(creds)} ══\n")

        custom = await list_custom(creds)
        saved = await list_saved(creds)

        def matches(a: dict) -> bool:
            return not needle or needle.lower() in (a.get("name") or "").lower()

        print("── Custom Audiences (CSV uploads, LALs, IG engagers) ──")
        custom = [a for a in custom if matches(a)]
        for a in custom:
            subtype = a.get("subtype") or "—"
            print(f"  {a['id']:<22} {subtype:<10} {fmt_count(a):<12} {a.get('name')}")
        if not custom:
            print("  (none)")

        print("\n── Saved Audiences (targeting templates) ──")
        saved = [a for a in saved if matches(a)]
        for a in saved:
            print(f"  {a['id']:<22} {fmt_count(a):<12} {a.get('name')}")
        if not saved:
            print("  (none)")
        print()
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
