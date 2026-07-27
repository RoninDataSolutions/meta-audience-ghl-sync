"""
Phase 7 — Create Campaign 1 (YogiSoul Playbook §7).

Creates the OUTCOME_SALES campaign + 1 ad set + 3 ads, all PAUSED, wired to:
  - Master Saved Audience (provided via --saved-audience-id)
  - LAL 1% from Phase 4 (auto-discovered from out/phase4_lookalikes_*.json)
  - $15/day daily budget at ad-set level (CBO off)
  - Optimization: OFFSITE_CONVERSIONS for the Purchase event (CAPI dataset)
  - Manual placements: IG Feed + IG Reels + IG Stories + FB Feed only
  - Status: PAUSED  (always — flip to active in Ads Manager after review)

Workflow:
  1. You upload the raw video/image assets in Meta Business Suite to get back:
       - 2 video IDs   (Trimester Safety reel, Format Clarity reel)
       - 5 image hashes (carousel slides 1-5)
  2. Run this script with those IDs. It creates ad creatives + 3 ads against
     the ad set, hardcoding the ad copy from playbook §9.
  3. Review everything in Ads Manager, then flip the campaign to ACTIVE.

If you only have the campaign+ad-set ready but no creative IDs yet, omit
the creative flags — the script creates the campaign+ad-set and skips ads,
so you can re-run with --ads-only later.

Idempotent — re-runs reuse existing campaign / ad set / ads by name.

Required flags (always):
    --saved-audience-id  ID of the Master Saved Audience (Phase 5)
    --page-id            Facebook Page ID
    --ig-account-id      Instagram Business Account ID (numeric)

Optional creative flags (provide all to create ads):
    --video-id-trimester   Meta video ID for the Trimester Safety reel
    --video-id-format      Meta video ID for the Format Clarity reel
    --image-hash-1 ... --image-hash-5    Image hashes for the 5 carousel slides

Other optional flags:
    --dataset-id         CAPI dataset ID  (default: from credentials)
    --daily-budget       Whole dollars    (default: 15)
    --month-tag          e.g. 'May 2026'  (default: current UTC month)
    --landing-url        Destination URL  (default: https://yogisoul.yoga)
    --map <path>         Override the Phase 4 lookalike map
    --no-lal             Skip LAL targeting (Saved Audience alone). Use when
                         your buyer seed is too small for Meta to build a LAL
                         (<100 US-matched profiles).
    --ads-only           Skip campaign+ad-set, only create ads (reads
                         out/phase7_campaign.json from a prior run)
    --yes / -y           Skip the confirm prompt

Run:
    docker exec -it ghl-meta-sync python scripts/phase7_create_campaign.py \\
        --saved-audience-id 23850000000000000 \\
        --page-id 100000000000000 \\
        --ig-account-id 17841400000000000 \\
        --video-id-trimester 1234567890 \\
        --video-id-format 1234567891 \\
        --image-hash-1 abcdef... --image-hash-2 ... --image-hash-3 ... \\
        --image-hash-4 ... --image-hash-5 ...
"""

import asyncio
import json
import sys
import time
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


# ── Playbook constants (§7) ──────────────────────────────────────────────────

OBJECTIVE = "OUTCOME_SALES"
DESTINATION_TYPE = "WEBSITE"
OPTIMIZATION_GOAL = "OFFSITE_CONVERSIONS"
BILLING_EVENT = "IMPRESSIONS"
CUSTOM_EVENT_TYPE = "PURCHASE"
ATTRIBUTION_WINDOWS = ["7d_click", "1d_view"]

PUBLISHER_PLATFORMS = ["facebook", "instagram"]
FACEBOOK_POSITIONS = ["feed"]
INSTAGRAM_POSITIONS = ["stream", "story", "reels"]

DEFAULT_LANDING_URL = "https://yogisoul.yoga"
CTA_TYPE = "BOOK_NOW"

# ── Playbook §9 ad copy ─────────────────────────────────────────────────────

REEL_TRIMESTER = {
    "ad_name":       "YS — Reel — Trimester Safety",
    "creative_name": "Creative — Trimester Safety Reel",
    "primary_text": (
        "2nd or 3rd trimester — I've got you 🤰 "
        "Every class is designed around where YOUR body is right now. "
        "Online, live on Zoom, and your first one is completely free. "
        "Use code FREETRIAL at checkout — link in bio to book 💚"
    ),
    "headline":    "Safe for 2nd & 3rd trimester — first class free",
    "description": "Live online prenatal yoga · First class free",
}

REEL_FORMAT = {
    "ad_name":       "YS — Reel — Format Clarity",
    "creative_name": "Creative — Format Clarity Reel",
    "primary_text": (
        "Whether you're in your 2nd or 3rd trimester, I've got a class built for "
        "exactly where you are 🌿 Breathwork, meditation, and gentle movement — "
        "all online on Zoom. Try your first class FREE using code FREETRIAL 🙌 "
        "Link in bio to book."
    ),
    "headline":    "Live online prenatal yoga — 2nd & 3rd trimester",
    "description": "Designed for your trimester · First class free",
}

CAROUSEL = {
    "ad_name":       "YS — Carousel — Free Trial",
    "creative_name": "Creative — Free Trial Carousel",
    "primary_text": (
        "The #1 thing I hear from mamas before their first class: "
        "\"I wish I'd started sooner.\" Use code FREETRIAL and try it free "
        "this week 🌿 Link in bio 👆"
    ),
    "headline":    "Your first prenatal yoga class is on me",
    "description": "Use code FREETRIAL at checkout",
    "slides": [
        {"name": "Your first class is on me",       "description": "Free trial · live on Zoom"},
        {"name": "Here's what happens when you book", "description": "You get a Zoom link instantly"},
        {"name": "What we cover in class",          "description": "Breathwork · gentle movement · guided meditation"},
        {"name": "Safe for 2nd & 3rd trimester",    "description": "OB-informed and adapts to where you are"},
        {"name": "Use code FREETRIAL at checkout",  "description": "No card drama. Just show up."},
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
            # CBO off (playbook §7.1) — required for ad-set-level budgets.
            # Disable cross-adset budget sharing since this campaign has only
            # one ad set anyway.
            "is_adset_budget_sharing_enabled": False,
        },
    )


async def fetch_saved_audience_targeting(saved_audience_id: str, creds) -> dict:
    """
    Meta API doesn't accept `saved_audiences` inside a targeting spec — that's
    a UI concept only. We fetch the Saved Audience's stored targeting JSON and
    inline it on the ad set.
    """
    body = await _request(
        "get",
        f"{BASE_URL}/{saved_audience_id}",
        params={"access_token": _token(creds), "fields": "id,name,targeting"},
    )
    spec = body.get("targeting") or {}
    if not spec:
        raise RuntimeError(
            f"Saved Audience {saved_audience_id} has no targeting field. "
            f"Verify the ID points to a Saved Audience (not Custom/Lookalike)."
        )
    return spec


async def create_adset(
    name: str,
    campaign_id: str,
    daily_budget_dollars: int,
    saved_audience_id: str | None,
    lal_audience_id: str | None,
    dataset_id: str,
    page_id: str,
    creds,
) -> dict:
    acct = _ad_account(creds)

    if saved_audience_id:
        # Inline the Saved Audience's targeting JSON. Meta API doesn't accept
        # saved_audiences as a targeting field directly.
        targeting = await fetch_saved_audience_targeting(saved_audience_id, creds)
    else:
        # No Saved Audience provided — minimal targeting. User will apply the
        # Master Template in Ads Manager UI after creation.
        targeting = {"geo_locations": {"countries": ["US"]}}

    targeting["publisher_platforms"] = PUBLISHER_PLATFORMS
    targeting["facebook_positions"] = FACEBOOK_POSITIONS
    targeting["instagram_positions"] = INSTAGRAM_POSITIONS
    if lal_audience_id:
        existing = targeting.get("custom_audiences") or []
        existing.append({"id": lal_audience_id})
        targeting["custom_audiences"] = existing
    return await _request(
        "post",
        f"{BASE_URL}/{acct}/adsets",
        params={"access_token": _token(creds)},
        json={
            "name": name,
            "campaign_id": campaign_id,
            "status": "PAUSED",
            "daily_budget": daily_budget_dollars * 100,  # cents
            "billing_event": BILLING_EVENT,
            "optimization_goal": OPTIMIZATION_GOAL,
            "destination_type": DESTINATION_TYPE,
            "attribution_spec": [
                {"event_type": "CLICK_THROUGH", "window_days": 7},
                {"event_type": "VIEW_THROUGH", "window_days": 1},
            ],
            "promoted_object": {
                "pixel_id": dataset_id,
                "custom_event_type": CUSTOM_EVENT_TYPE,
                "page_id": page_id,
            },
            "targeting": targeting,
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
        },
    )


# ── Asset upload helpers (video + image) ─────────────────────────────────────

async def upload_video(file_path: Path, title: str, creds) -> str:
    """
    Upload a video file (non-resumable; ok up to ~1GB).
    Returns the video_id; the video then enters async processing.
    """
    acct = _ad_account(creds)
    size_mb = file_path.stat().st_size / 1024 / 1024
    print(f"   ⤴  uploading '{file_path.name}'  ({size_mb:.1f} MB) — may take 1–3 min")
    async with httpx.AsyncClient(timeout=900) as client:
        with open(file_path, "rb") as f:
            files = {"source": (file_path.name, f, "video/mp4")}
            data = {"access_token": _token(creds), "title": title, "name": title}
            resp = await client.post(f"{BASE_URL}/{acct}/advideos", data=data, files=files)
    if resp.status_code >= 400:
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        raise RuntimeError(f"Video upload {resp.status_code}: {body}")
    video_id = resp.json().get("id")
    print(f"   ✓ uploaded video_id={video_id} — now processing")
    return video_id


async def wait_for_video_ready(video_id: str, creds, timeout_sec: int = 600) -> None:
    """Poll Meta until the video status is 'ready'."""
    deadline = time.time() + timeout_sec
    last_status = None
    async with httpx.AsyncClient(timeout=30) as client:
        while time.time() < deadline:
            resp = await client.get(
                f"{BASE_URL}/{video_id}",
                params={"access_token": _token(creds), "fields": "status"},
            )
            resp.raise_for_status()
            raw = resp.json().get("status")
            # Meta returns either a string ("ready") or an object {video_status: "ready"}
            if isinstance(raw, dict):
                status = raw.get("video_status") or raw.get("status")
            else:
                status = raw
            if status == "ready":
                print(f"   ✓ video {video_id} ready")
                return
            if status == "error":
                raise RuntimeError(f"Video {video_id} failed processing")
            if status != last_status:
                print(f"   ⏳ video {video_id} status={status}…")
                last_status = status
            await asyncio.sleep(8)
    raise TimeoutError(f"Video {video_id} not ready after {timeout_sec}s")


async def get_video_thumbnail_url(video_id: str, creds) -> str:
    """
    Meta auto-generates several thumbnails after a video is processed.
    Returns the URL of the preferred thumbnail (or first available).
    """
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{BASE_URL}/{video_id}/thumbnails",
            params={"access_token": _token(creds)},
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Thumbnail fetch {resp.status_code}: {resp.text}")
    thumbs = resp.json().get("data", []) or []
    if not thumbs:
        raise RuntimeError(f"No thumbnails available for video {video_id}")
    preferred = next((t for t in thumbs if t.get("is_preferred")), thumbs[0])
    url = preferred.get("uri")
    if not url:
        raise RuntimeError(f"Thumbnail has no uri: {preferred}")
    return url


async def upload_image(file_path: Path, creds) -> str:
    """Upload an image file. Returns the image_hash for use in carousel creatives."""
    acct = _ad_account(creds)
    print(f"   ⤴  uploading '{file_path.name}'")
    async with httpx.AsyncClient(timeout=120) as client:
        with open(file_path, "rb") as f:
            files = {file_path.name: (file_path.name, f, "image/jpeg")}
            data = {"access_token": _token(creds)}
            resp = await client.post(f"{BASE_URL}/{acct}/adimages", data=data, files=files)
    if resp.status_code >= 400:
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        raise RuntimeError(f"Image upload {resp.status_code}: {body}")
    images = resp.json().get("images", {})
    # response shape: {"images": {"<filename>": {"hash": "...", "url": "..."}}}
    first = next(iter(images.values()), {})
    image_hash = first.get("hash")
    if not image_hash:
        raise RuntimeError(f"No hash returned for {file_path.name}: {resp.json()}")
    print(f"   ✓ uploaded image_hash={image_hash}")
    return image_hash


# ── Ad creative + ad helpers ─────────────────────────────────────────────────

async def find_creative_by_name(name: str, creds) -> dict | None:
    acct = _ad_account(creds)
    result = await _request(
        "get",
        f"{BASE_URL}/{acct}/adcreatives",
        params={
            "access_token": _token(creds),
            "fields": "id,name",
            "limit": 200,
        },
    )
    for c in result.get("data", []):
        if c.get("name") == name:
            return c
    return None


async def find_ad_by_name(name: str, adset_id: str, creds) -> dict | None:
    result = await _request(
        "get",
        f"{BASE_URL}/{adset_id}/ads",
        params={
            "access_token": _token(creds),
            "fields": "id,name,status",
            "limit": 50,
        },
    )
    for a in result.get("data", []):
        if a.get("name") == name:
            return a
    return None


async def create_video_creative(
    name: str,
    page_id: str,
    ig_account_id: str,
    video_id: str,
    thumbnail_url: str,
    headline: str,
    primary_text: str,
    description: str,
    landing_url: str,
    creds,
) -> dict:
    acct = _ad_account(creds)
    object_story_spec = {
        "page_id": page_id,
        "instagram_user_id": ig_account_id,
        "video_data": {
            "video_id": video_id,
            "title": headline,
            "message": primary_text,
            "link_description": description,
            "image_url": thumbnail_url,
            "call_to_action": {
                "type": CTA_TYPE,
                "value": {"link": landing_url},
            },
        },
    }
    return await _request(
        "post",
        f"{BASE_URL}/{acct}/adcreatives",
        params={"access_token": _token(creds)},
        json={"name": name, "object_story_spec": object_story_spec},
    )


async def create_carousel_creative(
    name: str,
    page_id: str,
    ig_account_id: str,
    image_hashes: list[str],
    slide_meta: list[dict],
    headline: str,
    primary_text: str,
    description: str,
    landing_url: str,
    creds,
) -> dict:
    acct = _ad_account(creds)
    child_attachments = []
    for i, (img_hash, slide) in enumerate(zip(image_hashes, slide_meta)):
        child_attachments.append({
            "link": landing_url,
            "image_hash": img_hash,
            "name": slide["name"],
            "description": slide["description"],
            "call_to_action": {
                "type": CTA_TYPE,
                "value": {"link": landing_url},
            },
        })
    object_story_spec = {
        "page_id": page_id,
        "instagram_user_id": ig_account_id,
        "link_data": {
            "link": landing_url,
            "message": primary_text,
            "name": headline,
            "description": description,
            "child_attachments": child_attachments,
            "call_to_action": {
                "type": CTA_TYPE,
                "value": {"link": landing_url},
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


async def get_or_create_creative_video(spec: dict, video_id: str, page_id: str, ig_id: str, url: str, creds) -> str:
    existing = await find_creative_by_name(spec["creative_name"], creds)
    if existing:
        print(f"   ✓ creative exists  id={existing['id']}  ({spec['creative_name']})")
        return existing["id"]
    thumbnail_url = await get_video_thumbnail_url(video_id, creds)
    print(f"   ✓ thumbnail picked")
    created = await create_video_creative(
        name=spec["creative_name"],
        page_id=page_id,
        ig_account_id=ig_id,
        video_id=video_id,
        thumbnail_url=thumbnail_url,
        headline=spec["headline"],
        primary_text=spec["primary_text"],
        description=spec["description"],
        landing_url=url,
        creds=creds,
    )
    print(f"   ✓ creative created id={created['id']}  ({spec['creative_name']})")
    return created["id"]


async def get_or_create_creative_carousel(image_hashes: list[str], page_id: str, ig_id: str, url: str, creds) -> str:
    existing = await find_creative_by_name(CAROUSEL["creative_name"], creds)
    if existing:
        print(f"   ✓ creative exists  id={existing['id']}  ({CAROUSEL['creative_name']})")
        return existing["id"]
    created = await create_carousel_creative(
        name=CAROUSEL["creative_name"],
        page_id=page_id,
        ig_account_id=ig_id,
        image_hashes=image_hashes,
        slide_meta=CAROUSEL["slides"],
        headline=CAROUSEL["headline"],
        primary_text=CAROUSEL["primary_text"],
        description=CAROUSEL["description"],
        landing_url=url,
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


# ── Phase 4 LAL discovery ────────────────────────────────────────────────────

def latest_phase4_map() -> Path | None:
    return next(iter(sorted(out_dir().glob("phase4_lookalikes_*.json"), reverse=True)), None)


def extract_lal_id(map_file: Path) -> str | None:
    with open(map_file, "r", encoding="utf-8") as f:
        payload = json.load(f)
    for src, result in (payload.get("lookalikes") or {}).items():
        if result.get("lookalike_id"):
            return result["lookalike_id"]
    return None


# ── Main ─────────────────────────────────────────────────────────────────────

async def main() -> int:
    if "--help" in sys.argv or "--help-flags" in sys.argv:
        show_help()
        return 0

    saved_audience_id = parse_arg("--saved-audience-id")  # optional
    page_id = require_arg("--page-id")
    ig_account_id = require_arg("--ig-account-id")
    daily_budget = int(parse_arg("--daily-budget") or "15")
    month_tag = parse_arg("--month-tag") or datetime.now(timezone.utc).strftime("%B %Y")
    landing_url = parse_arg("--landing-url") or DEFAULT_LANDING_URL
    map_arg = parse_arg("--map")
    map_file = Path(map_arg) if map_arg else latest_phase4_map()
    ads_only = "--ads-only" in sys.argv
    no_lal = "--no-lal" in sys.argv

    # Existing flag: pass a pre-uploaded video_id
    video_trimester = parse_arg("--video-id-trimester")
    video_format = parse_arg("--video-id-format")
    # New flag: pass a local file path; script uploads it and gets the id
    reel_trimester_path = parse_arg("--reel-trimester")
    reel_format_path = parse_arg("--reel-format")
    # Carousel: 5 slots, each can be either a path or an existing hash
    image_hashes = [parse_arg(f"--image-hash-{i}") for i in range(1, 6)]
    carousel_paths = [parse_arg(f"--carousel-{i}") for i in range(1, 6)]

    have_trimester = bool(video_trimester or reel_trimester_path)
    have_format = bool(video_format or reel_format_path)
    have_carousel = all(h or p for h, p in zip(image_hashes, carousel_paths))
    will_make_any_ad = have_trimester or have_format or have_carousel

    campaign_name = f"YS — Conversions — Prenatal Yoga — {month_tag}"
    adset_name = "YS — Conv — Buyer LAL 1% — F25-44 — 10 States"

    banner(
        "Phase 7 — Create Campaign 1 (Conversions)",
        f"Account: {YOGISOUL_ACCOUNT_ID}   ·   PAUSED launch   ·   ${daily_budget}/day",
    )

    lal_id: str | None = None
    if no_lal:
        section("Inputs")
        print(f"   --no-lal            : ad set will use Saved Audience targeting only")
    else:
        if not map_file or not map_file.exists():
            print("❌ No Phase 4 lookalike map found. Run Phase 4 first, or pass --no-lal "
                  "to ship without LAL targeting.")
            return 2
        lal_id = extract_lal_id(map_file)
        if not lal_id:
            print(f"❌ No lookalike_id in {map_file}. Did Phase 4 succeed? "
                  f"Re-run with --no-lal to skip.")
            return 2
        section("Inputs")
        print(f"   Phase 4 LAL map     : {map_file}")
        print(f"   LAL audience id     : {lal_id}")
    print(f"   Saved audience id   : {saved_audience_id}")
    print(f"   Page id             : {page_id}")
    print(f"   Instagram acct id   : {ig_account_id}")
    print(f"   Campaign name       : {campaign_name}")
    print(f"   Ad set name         : {adset_name}")
    print(f"   Daily budget        : ${daily_budget} ({daily_budget * 100} cents)")

    with SessionLocal() as db:
        creds = resolve(YOGISOUL_ACCOUNT_ID, db)
        if not creds.has_meta():
            print("❌ Meta credentials missing for this account.")
            return 2
        dataset_id = parse_arg("--dataset-id") or creds.meta_capi_dataset_id
        if not dataset_id:
            print("❌ No CAPI dataset id. Pass --dataset-id or set it in credentials.")
            return 2
        print(f"   CAPI dataset id     : {dataset_id}")

        section("Plan")
        if not ads_only:
            print(f"   1. Create campaign  '{campaign_name}'   (PAUSED, OUTCOME_SALES)")
            print(f"   2. Create ad set    '{adset_name}'   (PAUSED, ${daily_budget}/day)")
            if saved_audience_id:
                print(f"      ├ saved audience  {saved_audience_id}  (geo + age + gender + interests + exclusions)")
            else:
                print(f"      ├ saved audience  — none, apply in Meta UI after —")
                print(f"      ├ base targeting  US + placements only")
            if lal_id:
                print(f"      ├ LAL audience    {lal_id}  (primary targeting)")
            print(f"      ├ optimization    Purchase via CAPI ({dataset_id})")
            print(f"      └ placements      IG Feed/Reels/Stories + FB Feed only")
        else:
            print(f"   --ads-only: skipping campaign + ad-set creation.")

        if will_make_any_ad:
            print(f"   3. Create the following ads (PAUSED), uploading assets as needed:")
            if have_trimester:
                src = reel_trimester_path or f"video_id {video_trimester}"
                print(f"      ├ '{REEL_TRIMESTER['ad_name']}'   ← {src}")
            if have_format:
                src = reel_format_path or f"video_id {video_format}"
                print(f"      ├ '{REEL_FORMAT['ad_name']}'      ← {src}")
            if have_carousel:
                print(f"      └ '{CAROUSEL['ad_name']}'   ← 5 carousel slots")
            print(f"      All link to {landing_url} with CTA: {CTA_TYPE}")
        else:
            print(f"   3. ⏭  Skipping ad creation (no creative inputs provided)")
            print(f"      Re-run later with --reel-trimester PATH / --reel-format PATH /")
            print(f"      --carousel-1..5 PATH (or --video-id-* / --image-hash-* if already uploaded).")

        if not confirm("\nProceed?"):
            print("Aborted — nothing created.")
            return 1

        # ── 1 + 2. Campaign + Ad set (skip if --ads-only) ──────────────────
        if ads_only:
            prior_path = out_dir() / "phase7_campaign.json"
            if not prior_path.exists():
                print(f"❌ --ads-only requires {prior_path} from a previous run.")
                return 2
            with open(prior_path, "r", encoding="utf-8") as f:
                prior = json.load(f)
            campaign_id = prior["campaign_id"]
            adset_id = prior["adset_id"]
            print(f"   ↺ reusing campaign id={campaign_id}, ad set id={adset_id}")
        else:
            section("Step 1 — Campaign")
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

            section("Step 2 — Ad set")
            existing_adset = await find_adset_by_name(adset_name, campaign_id, creds)
            if existing_adset:
                adset_id = existing_adset["id"]
                print(f"   ✓ already exists  id={adset_id}  status={existing_adset.get('status')}")
            else:
                try:
                    created = await create_adset(
                        adset_name,
                        campaign_id,
                        daily_budget,
                        saved_audience_id,
                        lal_id,
                        dataset_id,
                        page_id,
                        creds,
                    )
                    adset_id = created["id"]
                    print(f"   ✓ created  id={adset_id}")
                except Exception as e:
                    print(f"   ❌ {e}")
                    return 2

        # ── 3. Creatives + Ads (whichever inputs were provided) ────────────
        ad_results: dict[str, str] = {}

        async def resolve_video_id(path_arg: str | None, id_arg: str | None, title: str) -> str | None:
            if id_arg:
                return id_arg
            if not path_arg:
                return None
            p = Path(path_arg)
            if not p.exists():
                raise RuntimeError(f"Video file not found: {p}")
            vid = await upload_video(p, title, creds)
            await wait_for_video_ready(vid, creds)
            return vid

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

        if will_make_any_ad:
            try:
                if have_trimester:
                    section("Step 3a — Reel: Trimester Safety")
                    vid = await resolve_video_id(reel_trimester_path, video_trimester, REEL_TRIMESTER["ad_name"])
                    creative_id = await get_or_create_creative_video(
                        REEL_TRIMESTER, vid, page_id, ig_account_id, landing_url, creds,
                    )
                    ad_results[REEL_TRIMESTER["ad_name"]] = await get_or_create_ad(
                        REEL_TRIMESTER["ad_name"], adset_id, creative_id, creds,
                    )
                if have_format:
                    section("Step 3b — Reel: Format Clarity")
                    vid = await resolve_video_id(reel_format_path, video_format, REEL_FORMAT["ad_name"])
                    creative_id = await get_or_create_creative_video(
                        REEL_FORMAT, vid, page_id, ig_account_id, landing_url, creds,
                    )
                    ad_results[REEL_FORMAT["ad_name"]] = await get_or_create_ad(
                        REEL_FORMAT["ad_name"], adset_id, creative_id, creds,
                    )
                if have_carousel:
                    section("Step 3c — Carousel: Free Trial")
                    hashes = await resolve_image_hashes()
                    creative_id = await get_or_create_creative_carousel(
                        hashes, page_id, ig_account_id, landing_url, creds,
                    )
                    ad_results[CAROUSEL["ad_name"]] = await get_or_create_ad(
                        CAROUSEL["ad_name"], adset_id, creative_id, creds,
                    )
            except Exception as e:
                print(f"   ❌ {e}")
                return 2

        # ── 4. Persist for downstream scripts ──────────────────────────────
        out_path = out_dir() / "phase7_campaign.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump({
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "adset_id": adset_id,
                "adset_name": adset_name,
                "page_id": page_id,
                "ig_account_id": ig_account_id,
                "lal_id": lal_id,
                "saved_audience_id": saved_audience_id,
                "dataset_id": dataset_id,
                "landing_url": landing_url,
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
        if not saved_audience_id:
            print(f"     1a. ⚠  Edit the ad set → Audience → load Saved Audience")
            print(f"          'YS — Master Template — F25-44 — 10 States — 20260513'")
        print(f"     2. Verify ad set targeting, budget, optimization event")
        print(f"     3. Verify each ad's creative preview on IG Feed/Reels/Stories + FB Feed")
        print(f"     4. Submit ads for review (Meta takes 1-24h)")
        print(f"     5. Wait for ads to show 'Active' under Delivery (post-review)")
        print(f"     6. Confirm the buyer LAL reads 'audience_ready'")
        print(f"     7. Flip the campaign toggle to ACTIVE.")
        if not will_make_any_ad:
            print()
            print(f"   To add ads in a follow-up run:")
            print(f"     python scripts/phase7_create_campaign.py --ads-only \\")
            print(f"       --page-id {page_id} --ig-account-id {ig_account_id} \\")
            print(f"       --reel-trimester ./meta_add_2.mp4 --reel-format ./meta_add_1.mp4 \\")
            print(f"       --carousel-1 path/to/slide1.jpg ... --carousel-5 ...")
        print()
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
