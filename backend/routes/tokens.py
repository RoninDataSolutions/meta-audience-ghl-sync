"""
Token validation + env-fallback audit.

Two endpoints:
  GET /api/health/tokens         → live-test every credential for an account
  GET /api/health/token-audit    → grep the codebase for direct env-token refs
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from services.credential_resolver import (
    AccountCredentials,
    default_account_id,
    resolve,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Live validation ──────────────────────────────────────────────────────────

def _mask(val: str | None) -> str:
    if not val:
        return ""
    if len(val) <= 12:
        return "***"
    return f"{val[:6]}…{val[-4:]} (len={len(val)})"


def _source_of(account_id: Optional[str], creds: AccountCredentials, field: str) -> str:
    """Was this credential loaded from SM (the account secret) or env fallback?"""
    if not account_id:
        return "env"
    # If we resolved an account_id but the field still equals what's in settings,
    # it might be that SM had no value for this field. Hard to tell perfectly
    # without a second SM call — for now report 'sm' when account_id is set.
    env_val = getattr(settings, field.upper(), "") or ""
    cur_val = getattr(creds, field, "") or ""
    if cur_val and cur_val == env_val and account_id:
        return "sm (matches env)"
    return "sm" if account_id else "env"


async def _test_meta_graph(token: str) -> dict:
    if not token:
        return {"valid": False, "error": "not configured"}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"https://graph.facebook.com/v21.0/me?access_token={token}")
        if r.status_code == 200:
            return {"valid": True, "detail": r.json()}
        return {"valid": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    except Exception as e:
        return {"valid": False, "error": str(e)[:300]}


async def _test_meta_capi(dataset_id: str, token: str) -> dict:
    if not (dataset_id and token):
        return {"valid": False, "error": "not configured"}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(
                f"https://graph.facebook.com/v21.0/{dataset_id}"
                f"?fields=name,last_fired_time&access_token={token}"
            )
        if r.status_code == 200:
            return {"valid": True, "detail": r.json()}
        return {"valid": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    except Exception as e:
        return {"valid": False, "error": str(e)[:300]}


async def _test_ghl(api_key: str, location_id: str) -> dict:
    """Test GHL by calling /contacts/ — the scope the app actually uses.

    /locations/{id} requires `locations.readonly` which Private Integration
    Tokens (`pit-…`) often don't have. /contacts/ only needs `contacts.readonly`
    which every functional token in this system must have.
    """
    if not (api_key and location_id):
        return {"valid": False, "error": "not configured"}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(
                "https://services.leadconnectorhq.com/contacts/",
                params={"locationId": location_id, "limit": 1},
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Version": "2021-07-28",
                },
            )
        if r.status_code == 200:
            j = r.json()
            meta = j.get("meta") or {}
            return {"valid": True, "detail": {
                "total_contacts": meta.get("total"),
                "endpoint_tested": "/contacts/",
            }}
        return {"valid": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    except Exception as e:
        return {"valid": False, "error": str(e)[:300]}


async def _test_stripe(key: str) -> dict:
    if not key:
        return {"valid": False, "error": "not configured"}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(
                "https://api.stripe.com/v1/balance",
                auth=(key, ""),
            )
        if r.status_code == 200:
            j = r.json()
            return {"valid": True, "detail": {"livemode": j.get("livemode"),
                                              "available": j.get("available")}}
        return {"valid": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    except Exception as e:
        return {"valid": False, "error": str(e)[:300]}


@router.get("/health/tokens")
async def validate_tokens(
    account_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Live-test every credential for the selected account (or default)."""
    resolved_account = account_id or default_account_id(db)
    creds = resolve(account_id=resolved_account, db=db)

    # Run all four checks concurrently
    meta_graph, meta_capi, ghl, stripe = await asyncio.gather(
        _test_meta_graph(creds.meta_access_token),
        _test_meta_capi(creds.meta_capi_dataset_id, creds.meta_capi_access_token),
        _test_ghl(creds.ghl_api_key, creds.ghl_location_id),
        _test_stripe(creds.stripe_secret_key),
    )

    services = [
        {
            "service": "Meta Graph API",
            "field": "meta_access_token",
            "used_for": "Custom Audiences, Insights, ad management",
            "source": _source_of(resolved_account, creds, "meta_access_token"),
            "masked_key": _mask(creds.meta_access_token),
            **meta_graph,
        },
        {
            "service": "Meta CAPI",
            "field": "meta_capi_access_token",
            "used_for": "Server-side conversion events (Purchase, PageView)",
            "source": _source_of(resolved_account, creds, "meta_capi_access_token"),
            "masked_key": _mask(creds.meta_capi_access_token),
            "dataset_id": creds.meta_capi_dataset_id,
            **meta_capi,
        },
        {
            "service": "GoHighLevel",
            "field": "ghl_api_key",
            "used_for": "Contact pull, custom field reads, attribution data",
            "source": _source_of(resolved_account, creds, "ghl_api_key"),
            "masked_key": _mask(creds.ghl_api_key),
            "location_id": creds.ghl_location_id,
            "location_name": creds.ghl_location_name,
            **ghl,
        },
        {
            "service": "Stripe",
            "field": "stripe_secret_key",
            "used_for": "Transaction history, balance, customer lookup",
            "source": _source_of(resolved_account, creds, "stripe_secret_key"),
            "masked_key": _mask(creds.stripe_secret_key),
            **stripe,
        },
    ]

    return {
        "account_id": resolved_account,
        "checked_at": _now_iso(),
        "services": services,
        "summary": {
            "valid": sum(1 for s in services if s.get("valid")),
            "invalid": sum(1 for s in services if not s.get("valid")),
            "total": len(services),
        },
    }


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# ── Code audit (static grep) ──────────────────────────────────────────────────

# Pattern matches direct env-token reads. Distinguishes intentional fallbacks
# (creds.X or settings.X) from blind env reads (settings.X without a creds check
# nearby).
_TOKEN_FIELDS = [
    "META_ACCESS_TOKEN",
    "META_AD_ACCOUNT_ID",
    "META_CAPI_DATASET_ID",
    "META_CAPI_ACCESS_TOKEN",
    "GHL_API_KEY",
    "GHL_LOCATION_ID",
    "GHL_LOCATION_NAME",
    "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "CAPI_EVENT_SOURCE_URL",
    "CAPI_EVENT_NAME",
]


def _classify_line(line: str, path: str = "") -> str:
    """Heuristic classification of a line that references settings.SOME_TOKEN.

    Path-aware so files under scripts/ or named migrate_* default to 'migration'
    regardless of line content.
    """
    s = line.strip()
    plow = path.lower()

    # Path-based classifications first — relative path may be 'scripts/foo.py'
    # (no leading slash) or 'backend/scripts/foo.py'
    if "scripts/" in plow or plow.endswith(".sh") or "migrate" in plow:
        return "migration"
    if "credential_resolver" in plow:
        return "by_design"

    # `<any> or settings.X`  — intentional fallback (covers creds.X, account_id, etc.)
    if re.search(r"\bor\s+settings\.[A-Z_]+\b", s):
        return "fallback"
    # `settings.X or <other>` — also a fallback pattern (settings is the primary
    # but tolerates absence)
    if re.search(r"\bsettings\.[A-Z_]+\s+or\b", s):
        return "fallback"
    # `if creds else settings.X` — fallback inside helper funcs (also allow
    # `if creds else (... settings.X ...)` with parens)
    if re.search(r"if\s+creds\s+else\s+\(?[^)]*settings\.", s):
        return "fallback"
    # `creds.X if creds else settings.X` — same family
    if re.search(r"if\s+\w+\s+else\s+settings\.", s):
        return "fallback"
    # `(creds.has_X() or (settings.Y and settings.Z))` — composite presence check
    if re.search(r"creds\.\w+\(\).*or\s*\(.*settings\.", s):
        return "fallback"
    # Bare `if settings.X` — checking presence, feature toggle
    if re.search(r"^\s*if\s+settings\.", s):
        return "presence_check"
    # Migration / setup helpers in body text (defensive)
    if "create_secret" in s.lower() or "write_secret" in s.lower():
        return "migration"
    # Type-annotation defaults like `field: str = settings.X` — these are
    # dataclass defaults, not runtime reads; treat as by_design
    if re.search(r":\s*\w+\s*=\s*settings\.", s) and "AccountCredentials" not in s:
        return "fallback"
    return "direct"


@router.get("/health/token-audit")
def token_audit() -> dict:
    """Grep the deployed backend for env-token references and classify each.

    Runs inside the container, so the result always reflects shipped code (not
    your local working tree). Each hit is classified:
      - fallback       : `creds.X or settings.X` — fine, this is how the resolver works
      - presence_check : `if settings.X:` — checking whether feature is configured
      - migration      : inside a one-off migration / setup script
      - by_design      : inside credential_resolver itself
      - direct         : bare `settings.X_TOKEN` — most likely a bug to investigate
    """
    repo_root = "/app"  # docker workdir; falls back to project root locally
    if not os.path.isdir(repo_root):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    pattern = r"settings\.(" + "|".join(_TOKEN_FIELDS) + r")\b"
    cmd = ["grep", "-rnE", pattern, repo_root, "--include=*.py",
           "--exclude-dir=__pycache__", "--exclude-dir=venv", "--exclude-dir=.venv",
           "--exclude-dir=tests"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        raw = proc.stdout
    except Exception as e:
        return {"error": str(e), "hits": []}

    hits: list[dict] = []
    by_kind: dict[str, int] = {}
    for raw_line in raw.splitlines():
        # format: <path>:<lineno>:<content>
        m = re.match(r"^([^:]+):(\d+):(.*)$", raw_line)
        if not m:
            continue
        path, lineno, content = m.group(1), int(m.group(2)), m.group(3)
        # Skip pure comment lines — they're documentation, not runtime references
        if content.lstrip().startswith("#"):
            continue
        # normalize path so the UI shows project-relative
        rel = path.replace(repo_root + "/", "")
        if rel.startswith("/"):
            rel = rel[1:]
        # extract which token
        tm = re.search(r"settings\.([A-Z_]+)", content)
        token = tm.group(1) if tm else ""
        kind = _classify_line(content, rel)
        # Don't report inside the resolver itself — that's where the fallback lives.
        # Keep one summary entry pointing to it.
        if "credential_resolver.py" in rel and kind == "by_design":
            continue
        hits.append({
            "file": rel,
            "line": lineno,
            "token": token,
            "snippet": content.strip()[:200],
            "kind": kind,
        })
        by_kind[kind] = by_kind.get(kind, 0) + 1

    # Sort: direct (suspicious) first, then by file
    order = {"direct": 0, "presence_check": 1, "fallback": 2, "migration": 3, "by_design": 4}
    hits.sort(key=lambda h: (order.get(h["kind"], 9), h["file"], h["line"]))

    return {
        "checked_at": _now_iso(),
        "repo_root": repo_root,
        "fields_searched": _TOKEN_FIELDS,
        "counts": by_kind,
        "hits": hits,
    }
