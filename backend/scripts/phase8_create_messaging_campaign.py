"""
Phase 8 — Create Messaging Campaign (carousel-only, click-to-IG-Direct).

Mirrors Phase 7 but for the OUTCOME_ENGAGEMENT objective with Instagram
Direct as the destination. One ad set, one carousel ad, all PAUSED.

Audience + exclusions are inherited from the live Phase-7 Conversions ad set
(default 6959998076885) — we fetch its targeting JSON and inline it on the
new ad set so the two campaigns share the exact same audience.

Workflow:
  1. (Optional but recommended) Pass --carousel-1..5 pointing to local PNGs.
     The script uploads them and gets image_hashes back. Or pass
     --image-hash-1..5 if you already uploaded them in Ads Manager.
  2. Run this script — it creates campaign + ad set + 1 carousel ad.
  3. Review in Ads Manager, then flip to ACTIVE.

Idempotent — re-runs reuse existing campaign / ad set / ads by name.

Required flags:
    --page-id            Facebook Page ID
    --ig-account-id      Instagram Business Account ID (numeric)
    --ig-username        Instagram @handle (used for ig.me/m/{handle} link)

Optional flags:
    --source-adset-id    Adset to copy targeting from
                         (default: 6959998076885 — the Phase-7 Conv adset)
    --daily-budget       Whole dollars (default: 15)
    --month-tag          e.g. 'May 2026' (default: current UTC month)
    --carousel-1..5      Local image paths to upload
    --image-hash-1..5    Already-uploaded Meta image hashes
    --ads-only           Skip campaign+ad-set, only create ads (reads
                         out/phase8_campaign.json from a prior run)
    --yes / -y           Skip the confirm prompt

Run:
    docker exec -it ghl-meta-sync python scripts/phase8_create_messaging_campaign.py \\
        --page-id 108155458310126 \\
        --ig-account-id 17841449234344386 \\
        --ig-username yogisoul_radhika \\
        --carousel-1 /app/scripts/ads_carousel/1.png \\
        --carousel-2 /app/scripts/ads_carousel/2.png \\
        --carousel-3 /app/scripts/ads_carousel/3.png \\
        --carousel-4 /app/scripts/ads_carousel/4.png \\
        --carousel-5 /app/scripts/ads_carousel/5.png
"""

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

from playbook_common import (
    YOGISOUL_ACCOUNT_ID,
    banner,
    bootstrap_path,
    confirm,
    out_dir,
    section,
)

bootstrap_path()

from clients.meta_client import BASE_URL, _ad_account, _token  # noqa: E402
from services.credential_resolver import resolve  # noqa: E402
from database import SessionLocal  # noqa: E402


# ── Objective + delivery constants ───────────────────────────────────────────

OBJECTIVE = "OUTCOME_ENGAGEMENT"
DESTINATION_TYPE = "INSTAGRAM_DIRECT"
OPTIMIZATION_GOAL = "CONVERSATIONS"
BILLING_EVENT = "IMPRESSIONS"

# Placements — match Phase 7 (IG-first + FB Feed).
PUBLISHER_PLATFORMS = ["facebook", "instagram"]
FACEBOOK_POSITIONS = ["feed"]
INSTAGRAM_POSITIONS = ["stream", "story", "reels"]

# CTA + destination URL. For click-to-IG-Direct, link is ig.me/m/{handle}.
# MESSAGE_PAGE = Messenger-only; SEND_MESSAGE rejected by /adcreatives.
# INSTAGRAM_MESSAGE is the one Meta accepts for IG Direct click-to-message.
CTA_TYPE = "INSTAGRAM_MESSAGE"

# Default source ad set to copy targeting from (Phase 7 Conv ad set).
DEFAULT_SOURCE_ADSET_ID = "6959998076885"


# ── Ad copy (messaging-specific, approved by user) ───────────────────────────

CAROUSEL = {
    "ad_name":       "YS — Carousel — DM Free Class",
    "creative_name": "Creative — DM Free Class Carousel",
    "primary_text": (
        "DM me 'YOGA' and I'll send you a free pass to your first prenatal "
        "class 🤰💚 Live online on Zoom — designed for where YOUR body is "
        "right now. No card, no commitment, just show up."
    ),
    "headline":    "DM for your free prenatal class",
    "description": "Send a message to claim · Live on Zoom",
    "slides": [
        {"name": "DM me YOGA to claim your free class",
         "description": "No card. No commitment. Just show up."},
        {"name": "Here's what happens after you DM",
         "description": "You get a Zoom link right in the chat"},
        {"name": "What we cover in class",
         "description": "Breathwork · gentle movement · guided meditation"},
        {"name": "Safe for 2nd & 3rd trimester",
         "description": "OB-informed and adapts to where you are"},
        {"name": "Send YOGA to get started",
         "description": "Tap Send Message — I'll reply personally"},
    ],
}


# ── CLI parsing ──────────────────────────────────────────────────────────────

def parse_arg(flag: str, default: str | None = None) -> str | None:
    for i, a in enumerate(sys.argv):
        if a == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def require_arg(flag: str) -> str:
    v = parse_arg(flag)
    if not v:
        print(f"❌ Missing required flag: {flag}")
        print("    Run with --help-flags for usage.")
        sys.exit(2)
    return v


def show_help() -> None:
    print(__doc__)


# ── Meta API helpers ─────────────────────────────────────────────────────────

async def _request(method: str, url: str, **kwargs) -> dict:
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.request(method.upper(), url, **kwargs)
        if resp.status_code >= 400:
            try:
                body = resp.json()
            except Exception:
                body = resp.text
            raise RuntimeError(f"Meta API {resp.status_code}: {body}")
        return resp.json()


async def fetch_adset_targeting(adset_id: str, creds) -> dict:
    """Pull the targeting spec from an existing ad set so we can re-use it."""
    body = await _request(
        "get",
        f"{BASE_URL}/{adset_id}",
        params={"access_token": _token(creds), "fields": "id,name,targeting"},
    )
    spec = body.get("targeting") or {}
    if not spec:
        raise RuntimeError(
            f"Source ad set {adset_id} returned no targeting field. "
            f"Verify the ID and that your token has read access."
        )
    return spec


async def find_campaign_by_name(name: str, creds) -> dict | None:
    acct = _ad_account(creds)
    result = await _request(
        "get",
        f"{BASE_URL}/{acct}/campaigns",
        params={
            "access_token": _token(creds),
            "fields": "id,name,objective,status,effective_status",
            "filtering": f'[{{"field":"name","operator":"EQUAL","value":"{name}"}}]',
            "limit": 50,
        },
    )
    for c in result.get("data", []):
        if c.get("name") == name:
            return c
    return None


async def find_adset_by_name(name: str, campaign_id: str, creds) -> dict | None:
    result = await _request(
        "get",
        f"{BASE_URL}/{campaign_id}/adsets",
        params={
            "access_token": _token(creds),
            "fields": "id,name,status,daily_budget",
            "limit": 50,
        },
    )
    for s in result.get("data", []):
        if s.get("name") == name:
            return s
    return None


async def create_campaign(name: str, creds) -> dict:
    acct = _ad_account(creds)
    return await _request(
        "post",
        f"{BASE_URL}/{acct}/campaigns",
        params={"access_token": _token(creds)},
        json={
            "name": name,
            "objective": OBJECTIVE,
            "status": "PAUSED",
            "special_ad_categories": [],
            "buying_type": "AUCTION",
            "is_adset_budget_sharing_enabled": False,
        },
    )


async def create_adset(
    name: str,
    campaign_id: str,
    daily_budget_dollars: int,
    targeting: dict,
    page_id: str,
    creds,
) -> dict:
    acct = _ad_account(creds)
    # Force the same IG-first placement mix as Phase 7 so the comparison is clean.
    targeting = {**targeting}
    targeting["publisher_platforms"] = PUBLISHER_PLATFORMS
    targeting["facebook_positions"] = FACEBOOK_POSITIONS
    targeting["instagram_positions"] = INSTAGRAM_POSITIONS
    return await _request(
        "post",
        f"{BASE_URL}/{acct}/adsets",
        params={"access_token": _token(creds)},
        json={
            "name": name,
            "campaign_id": campaign_id,
            "status": "PAUSED",
            "daily_budget": daily_budget_dollars * 100,
            "billing_event": BILLING_EVENT,
            "optimization_goal": OPTIMIZATION_GOAL,
            "destination_type": DESTINATION_TYPE,
            "promoted_object": {"page_id": page_id},
            "targeting": targeting,
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
        },
    )


# ── Asset upload ─────────────────────────────────────────────────────────────

async def upload_image(file_path: Path, creds) -> str:
    acct = _ad_account(creds)
    print(f"   ⤴  uploading '{file_path.name}'")
    mime = "image/png" if file_path.suffix.lower() == ".png" else "image/jpeg"
    async with httpx.AsyncClient(timeout=120) as client:
        with open(file_path, "rb") as f:
            files = {file_path.name: (file_path.name, f, mime)}
            data = {"access_token": _token(creds)}
            resp = await client.post(f"{BASE_URL}/{acct}/adimages", data=data, files=files)
    if resp.status_code >= 400:
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        raise RuntimeError(f"Image upload {resp.status_code}: {body}")
    images = resp.json().get("images", {})
    first = next(iter(images.values()), {})
    image_hash = first.get("hash")
    if not image_hash:
        raise RuntimeError(f"No hash returned for {file_path.name}: {resp.json()}")
    print(f"   ✓ uploaded image_hash={image_hash}")
    return image_hash


# ── Creative + ad ───────────────────────────────────────────────────────────

async def find_creative_by_name(name: str, creds) -> dict | None:
    acct = _ad_account(creds)
    result = await _request(
        "get",
        f"{BASE_URL}/{acct}/adcreatives",
        params={"access_token": _token(creds), "fields": "id,name", "limit": 200},
    )
    for c in result.get("data", []):
        if c.get("name") == name:
            return c
    return None


async def find_ad_by_name(name: str, adset_id: str, creds) -> dict | None:
    result = await _request(
        "get",
        f"{BASE_URL}/{adset_id}/ads",
        params={"access_token": _token(creds), "fields": "id,name,status", "limit": 50},
    )
    for a in result.get("data", []):
        if a.get("name") == name:
            return a
    return None


async def create_carousel_creative(
    name: str,
    page_id: str,
    ig_account_id: str,
    ig_link: str,
    image_hashes: list[str],
    slide_meta: list[dict],
    headline: str,
    primary_text: str,
    description: str,
    creds,
) -> dict:
    acct = _ad_account(creds)
    child_attachments = []
    for img_hash, slide in zip(image_hashes, slide_meta):
        child_attachments.append({
            "link": ig_link,
            "image_hash": img_hash,
            "name": slide["name"],
            "description": slide["description"],
            "call_to_action": {
                "type": CTA_TYPE,
                "value": {"link": ig_link, "app_destination": "INSTAGRAM_DIRECT"},
            },
        })
    object_story_spec = {
        "page_id": page_id,
        "instagram_user_id": ig_account_id,
        "link_data": {
            "link": ig_link,
            "message": primary_text,
            "name": headline,
            "description": description,
            "child_attachments": child_attachments,
            "call_to_action": {
                "type": CTA_TYPE,
                "value": {"link": ig_link, "app_destination": "INSTAGRAM_DIRECT"},
            },
            "multi_share_optimized": True,
        },
    }
    return await _request(
        "post",
        f"{BASE_URL}/{acct}/adcreatives",
        params={"access_token": _token(creds)},
        json={"name": name, "object_story_spec": object_story_spec},
    )


async def get_or_create_creative_carousel(
    image_hashes: list[str],
    page_id: str,
    ig_id: str,
    ig_link: str,
    creds,
) -> str:
    existing = await find_creative_by_name(CAROUSEL["creative_name"], creds)
    if existing:
        print(f"   ✓ creative exists  id={existing['id']}  ({CAROUSEL['creative_name']})")
        return existing["id"]
    created = await create_carousel_creative(
        name=CAROUSEL["creative_name"],
        page_id=page_id,
        ig_account_id=ig_id,
        ig_link=ig_link,
        image_hashes=image_hashes,
        slide_meta=CAROUSEL["slides"],
        headline=CAROUSEL["headline"],
        primary_text=CAROUSEL["primary_text"],
        description=CAROUSEL["description"],
        creds=creds,
    )
    print(f"   ✓ creative created id={created['id']}  ({CAROUSEL['creative_name']})")
    return created["id"]


async def get_or_create_ad(ad_name: str, adset_id: str, creative_id: str, creds) -> str:
    existing = await find_ad_by_name(ad_name, adset_id, creds)
    if existing:
        print(f"   ✓ ad exists  id={existing['id']}  ({ad_name})")
        return existing["id"]
    acct = _ad_account(creds)
    result = await _request(
        "post",
        f"{BASE_URL}/{acct}/ads",
        params={"access_token": _token(creds)},
        json={
            "name": ad_name,
            "adset_id": adset_id,
            "creative": {"creative_id": creative_id},
            "status": "PAUSED",
        },
    )
    print(f"   ✓ ad created id={result['id']}  ({ad_name})")
    return result["id"]


# ── Main ─────────────────────────────────────────────────────────────────────

async def main() -> int:
    if "--help" in sys.argv or "--help-flags" in sys.argv:
        show_help()
        return 0

    page_id = require_arg("--page-id")
    ig_account_id = require_arg("--ig-account-id")
    ig_username = require_arg("--ig-username").lstrip("@")
    source_adset_id = parse_arg("--source-adset-id") or DEFAULT_SOURCE_ADSET_ID
    daily_budget = int(parse_arg("--daily-budget") or "15")
    month_tag = parse_arg("--month-tag") or datetime.now(timezone.utc).strftime("%B %Y")
    ads_only = "--ads-only" in sys.argv

    image_hashes = [parse_arg(f"--image-hash-{i}") for i in range(1, 6)]
    carousel_paths = [parse_arg(f"--carousel-{i}") for i in range(1, 6)]
    have_carousel = all(h or p for h, p in zip(image_hashes, carousel_paths))

    ig_link = f"https://ig.me/m/{ig_username}"

    campaign_name = f"YS — Messages — Prenatal Yoga — {month_tag}"
    adset_name = "YS — Msg — IG Direct — F25-44 — 10 States"

    banner(
        "Phase 8 — Create Messaging Campaign (IG Direct, carousel)",
        f"Account: {YOGISOUL_ACCOUNT_ID}   ·   PAUSED launch   ·   ${daily_budget}/day",
    )

    section("Inputs")
    print(f"   Source ad set       : {source_adset_id}  (targeting will be copied)")
    print(f"   Page id             : {page_id}")
    print(f"   Instagram acct id   : {ig_account_id}")
    print(f"   Instagram handle    : @{ig_username}  →  {ig_link}")
    print(f"   Campaign name       : {campaign_name}")
    print(f"   Ad set name         : {adset_name}")
    print(f"   Daily budget        : ${daily_budget} ({daily_budget * 100} cents)")

    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)
        if not creds.has_meta():
            print("❌ Meta credentials missing for this account.")
            return 2

        section("Plan")
        if not ads_only:
            print(f"   1. Fetch targeting from ad set {source_adset_id}")
            print(f"   2. Create campaign  '{campaign_name}'   (PAUSED, OUTCOME_ENGAGEMENT)")
            print(f"   3. Create ad set    '{adset_name}'   (PAUSED, ${daily_budget}/day)")
            print(f"      ├ targeting       inlined from source ad set (audience + exclusions)")
            print(f"      ├ optimization    CONVERSATIONS (Messages)")
            print(f"      ├ destination     INSTAGRAM_DIRECT")
            print(f"      └ placements      IG Feed/Reels/Stories + FB Feed only")
        else:
            print(f"   --ads-only: skipping campaign + ad-set creation.")

        if have_carousel:
            print(f"   4. Create 1 carousel ad (PAUSED), uploading any local PNGs first:")
            print(f"      └ '{CAROUSEL['ad_name']}'   ← 5 carousel slots → {ig_link}")
        else:
            print(f"   4. ⏭  Skipping ad creation (no carousel inputs provided)")
            print(f"      Re-run later with --ads-only --carousel-1..5 PATH")
            print(f"      (or --image-hash-1..5 if already uploaded).")

        if not confirm("\nProceed?"):
            print("Aborted — nothing created.")
            return 1

        # ── 1 + 2 + 3. Targeting + Campaign + Ad set ───────────────────────
        if ads_only:
            prior_path = out_dir() / "phase8_campaign.json"
            if not prior_path.exists():
                print(f"❌ --ads-only requires {prior_path} from a previous run.")
                return 2
            with open(prior_path, "r", encoding="utf-8") as f:
                prior = json.load(f)
            campaign_id = prior["campaign_id"]
            adset_id = prior["adset_id"]
            print(f"   ↺ reusing campaign id={campaign_id}, ad set id={adset_id}")
        else:
            section("Step 1 — Copy targeting from source ad set")
            try:
                targeting = await fetch_adset_targeting(source_adset_id, creds)
                ca = len(targeting.get("custom_audiences") or [])
                ex = len(targeting.get("excluded_custom_audiences") or [])
                geos = (targeting.get("geo_locations") or {}).get("regions") \
                    or (targeting.get("geo_locations") or {}).get("countries") or []
                print(f"   ✓ fetched targeting  ·  {ca} custom audience(s)  ·  "
                      f"{ex} exclusion(s)  ·  {len(geos)} geo region(s)")
            except Exception as e:
                print(f"   ❌ {e}")
                return 2

            section("Step 2 — Campaign")
            existing_campaign = await find_campaign_by_name(campaign_name, creds)
            if existing_campaign:
                campaign_id = existing_campaign["id"]
                print(f"   ✓ already exists  id={campaign_id}  status={existing_campaign.get('status')}")
            else:
                try:
                    created = await create_campaign(campaign_name, creds)
                    campaign_id = created["id"]
                    print(f"   ✓ created  id={campaign_id}")
                except Exception as e:
                    print(f"   ❌ {e}")
                    return 2

            section("Step 3 — Ad set")
            existing_adset = await find_adset_by_name(adset_name, campaign_id, creds)
            if existing_adset:
                adset_id = existing_adset["id"]
                print(f"   ✓ already exists  id={adset_id}  status={existing_adset.get('status')}")
            else:
                try:
                    created = await create_adset(
                        adset_name, campaign_id, daily_budget, targeting, page_id, creds,
                    )
                    adset_id = created["id"]
                    print(f"   ✓ created  id={adset_id}")
                except Exception as e:
                    print(f"   ❌ {e}")
                    return 2

        # ── 4. Creative + Ad ───────────────────────────────────────────────
        ad_results: dict[str, str] = {}

        async def resolve_image_hashes() -> list[str] | None:
            if not have_carousel:
                return None
            resolved: list[str] = []
            for i, (h, p) in enumerate(zip(image_hashes, carousel_paths), start=1):
                if h:
                    resolved.append(h)
                else:
                    fp = Path(p)
                    if not fp.exists():
                        raise RuntimeError(f"Carousel slide {i} not found: {fp}")
                    resolved.append(await upload_image(fp, creds))
            return resolved

        if have_carousel:
            try:
                section("Step 4 — Carousel: DM Free Class")
                hashes = await resolve_image_hashes()
                creative_id = await get_or_create_creative_carousel(
                    hashes, page_id, ig_account_id, ig_link, creds,
                )
                ad_results[CAROUSEL["ad_name"]] = await get_or_create_ad(
                    CAROUSEL["ad_name"], adset_id, creative_id, creds,
                )
            except Exception as e:
                print(f"   ❌ {e}")
                return 2

        # ── 5. Persist ─────────────────────────────────────────────────────
        out_path = out_dir() / "phase8_campaign.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump({
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "adset_id": adset_id,
                "adset_name": adset_name,
                "source_adset_id": source_adset_id,
                "page_id": page_id,
                "ig_account_id": ig_account_id,
                "ig_username": ig_username,
                "ig_link": ig_link,
                "ads": ad_results,
                "status": "PAUSED",
            }, f, indent=2)

        section("Done")
        print(f"   Campaign id : {campaign_id}")
        print(f"   Ad set id   : {adset_id}")
        if ad_results:
            print(f"   Ads created : {len(ad_results)}")
            for name, ad_id in ad_results.items():
                print(f"      {name}  →  {ad_id}")
        print(f"   Stored      : {out_path}")
        print()
        print(f"   Final review in Ads Manager:")
        print(f"     1. Open campaign '{campaign_name}'")
        print(f"     2. Verify ad set: audience matches Phase-7 Conv ad set, "
              f"destination = IG Direct, optimization = Conversations")
        print(f"     3. Verify the carousel preview on IG Feed/Reels/Stories + FB Feed")
        print(f"     4. Submit ads for review (Meta takes 1-24h)")
        print(f"     5. Flip the campaign toggle to ACTIVE.")
        print()
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
