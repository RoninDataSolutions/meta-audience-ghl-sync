"""
Conversion tracking pipeline:
  - GHL attribution extraction (utmFbclid from attributions[])
  - Meta CAPI event construction (zero health context)
  - End-to-end process_conversion orchestration
"""
import hashlib
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy.orm import Session

from clients.ghl_client import get_all_contacts
from config import settings
from models import MatchedConversion
from services.identity_resolver import match_stripe_to_ghl, normalize_phone

if TYPE_CHECKING:
    from services.credential_resolver import AccountCredentials

logger = logging.getLogger(__name__)


# ── GHL attribution extraction ───────────────────────────────────────────────

def extract_ghl_attribution(contact: dict) -> dict:
    """
    Pull Meta attribution fields from a GHL contact.
    fbclid lives in contact.attributions[].utmFbclid (not attributionSource).
    """
    # fbclid from attributions array
    fbclid = None
    for attr in contact.get("attributions") or []:
        val = attr.get("utmFbclid")
        if val:
            fbclid = val
            break

    # fbp from attributions or custom fields
    fbp = None
    for attr in contact.get("attributions") or []:
        val = attr.get("fbp") or attr.get("_fbp")
        if val:
            fbp = val
            break

    # UTM data from first attribution entry
    first_attr = (contact.get("attributions") or [{}])[0]
    source_url = first_attr.get("url") or first_attr.get("pageUrl") or ""

    utm_source = first_attr.get("utmSource") or _extract_param(source_url, "utm_source")
    utm_medium = first_attr.get("utmMedium") or _extract_param(source_url, "utm_medium")
    utm_campaign = first_attr.get("utmCampaign") or _extract_param(source_url, "utm_campaign")

    return {
        "fbclid": fbclid,
        "fbp": fbp,
        "utm_source": utm_source,
        "utm_medium": utm_medium,
        "utm_campaign": utm_campaign,
        "email": (contact.get("email") or "").lower().strip(),
        "phone": normalize_phone(contact.get("phone") or ""),
        "first_name": (contact.get("firstName") or "").strip(),
        "last_name": (contact.get("lastName") or "").strip(),
        "city": (contact.get("city") or "").strip(),
        "state": (contact.get("state") or "").strip(),
        "zip": (contact.get("postalCode") or "").strip(),
        "country": (contact.get("country") or "US").strip(),
    }


async def _sync_address_to_ghl(
    ghl_contact: dict,
    stripe_addr: dict,
    creds: "AccountCredentials | None",
) -> None:
    """
    PUT only the address fields GHL is missing. Idempotent and safe to call
    on every webhook — won't overwrite richer GHL data.

    Maps stripe_addr keys (city/state/zip/country) → GHL keys.
    """
    from clients.ghl_client import update_contact

    missing = {}
    if stripe_addr.get("city") and not ghl_contact.get("city"):
        missing["city"] = stripe_addr["city"]
    if stripe_addr.get("state") and not ghl_contact.get("state"):
        missing["state"] = stripe_addr["state"]
    if stripe_addr.get("zip") and not ghl_contact.get("postalCode"):
        missing["postalCode"] = stripe_addr["zip"]
    if stripe_addr.get("country") and not ghl_contact.get("country"):
        missing["country"] = stripe_addr["country"]

    if not missing:
        return
    try:
        await update_contact(ghl_contact["id"], missing, creds=creds)
        logger.info(f"Synced address to GHL contact {ghl_contact['id']}: {missing}")
    except Exception as e:
        # Non-fatal — CAPI still fires with the address from stripe_addr.
        logger.warning(f"Failed to sync address to GHL contact {ghl_contact['id']}: {e}")


def extract_stripe_address(stripe_session: dict) -> dict:
    """
    Pull billing address from a Stripe Checkout Session payload. Stripe sets
    customer_details.address when the Payment Link requires billing address.

    Returns a dict shaped like ghl_attribution so it merges cleanly:
        {city, state, zip, country}
    Empty fields are omitted, so callers can dict.update without clobbering.
    """
    if not isinstance(stripe_session, dict):
        return {}
    cd = stripe_session.get("customer_details") or {}
    addr = cd.get("address") if isinstance(cd, dict) else None
    if not isinstance(addr, dict):
        return {}
    out = {}
    if addr.get("city"):
        out["city"] = addr["city"].strip()
    if addr.get("state"):
        out["state"] = addr["state"].strip()
    if addr.get("postal_code"):
        out["zip"] = addr["postal_code"].strip()
    if addr.get("country"):
        out["country"] = addr["country"].strip()
    return out


def parse_client_reference_id(crid: str | None) -> dict:
    """
    Decode Stripe's client_reference_id into attribution fields.

    Format (set by the Webflow site's head snippet):
        fbclid~AbC123|utm_source~instagram|utm_campaign~yogi_spring

    Tolerates malformed input — returns empty dict rather than raising, so
    one bad pipe-segment can't kill the webhook.
    """
    if not crid or not isinstance(crid, str):
        return {}
    out: dict = {}
    for part in crid.split("|"):
        part = part.strip()
        if not part or "~" not in part:
            continue
        k, _, v = part.partition("~")
        k = k.strip().lower()
        if not k or not v:
            continue
        try:
            from urllib.parse import unquote
            v = unquote(v).strip()
        except Exception:
            v = v.strip()
        if v:
            out[k] = v[:500]  # defensive cap
    return out


def _extract_param(url: str, param: str) -> str | None:
    try:
        values = parse_qs(urlparse(url).query).get(param, [])
        return values[0] if values else None
    except Exception:
        return None


# ── CAPI event construction ──────────────────────────────────────────────────

def _sha256(value: str) -> str:
    return hashlib.sha256(value.lower().strip().encode()).hexdigest()


def build_capi_event(
    stripe_data: dict,
    ghl_attribution: dict,
    action_source: str = "website",
    creds: "AccountCredentials | None" = None,
) -> tuple[dict, str]:
    """
    Build a Meta CAPI event with zero health context.
    No product names, no URLs, no class types — only hashed PII + value.
    action_source: "website" (≤7 days) or "physical_store" (8–90 days).
    """
    event_name = (creds.capi_event_name if creds and creds.capi_event_name else None) or settings.CAPI_EVENT_NAME
    event_id = f"evt_{stripe_data['session_id']}_{uuid.uuid4().hex[:8]}"

    user_data: dict = {}

    email = ghl_attribution.get("email") or stripe_data.get("email", "")
    if email:
        user_data["em"] = [_sha256(email)]

    phone = ghl_attribution.get("phone") or stripe_data.get("phone", "")
    if phone and len(phone) >= 10:
        user_data["ph"] = [_sha256(f"1{phone}")]

    fn = ghl_attribution.get("first_name") or ""
    if not fn and stripe_data.get("name"):
        parts = stripe_data["name"].split()
        fn = parts[0] if parts else ""
    if fn:
        user_data["fn"] = [_sha256(fn)]

    ln = ghl_attribution.get("last_name") or ""
    if not ln and stripe_data.get("name"):
        parts = stripe_data["name"].split()
        ln = parts[-1] if len(parts) > 1 else ""
    if ln:
        user_data["ln"] = [_sha256(ln)]

    if ghl_attribution.get("city"):
        user_data["ct"] = [_sha256(ghl_attribution["city"])]
    if ghl_attribution.get("state"):
        user_data["st"] = [_sha256(ghl_attribution["state"])]
    if ghl_attribution.get("zip"):
        user_data["zp"] = [_sha256(ghl_attribution["zip"])]
    if ghl_attribution.get("country"):
        user_data["country"] = [_sha256(ghl_attribution["country"])]

    # Attribution identifiers — NOT hashed, Meta requires raw values
    if ghl_attribution.get("fbclid"):
        user_data["fbc"] = f"fb.1.{int(time.time())}.{ghl_attribution['fbclid']}"
    if ghl_attribution.get("fbp"):
        user_data["fbp"] = ghl_attribution["fbp"]

    event = {
        "event_name": event_name,
        "event_time": int(stripe_data["created_at"].timestamp()),
        "event_id": event_id,
        "action_source": action_source,
        "user_data": user_data,
        "custom_data": {
            "value": stripe_data["amount_cents"] / 100,
            "currency": stripe_data["currency"].upper(),
            # Deliberately no content_name / content_category / content_type
        },
    }

    event_source_url = (creds.capi_event_source_url if creds else None) or settings.CAPI_EVENT_SOURCE_URL
    if event_source_url:
        event["event_source_url"] = event_source_url

    return event, event_id


class CapiDisabledError(Exception):
    """Raised when CAPI_ENABLED is false — callers mark the record 'skipped'."""


async def send_to_meta_capi(event: dict, dataset_id: str, access_token: str) -> dict:
    if not settings.CAPI_ENABLED:
        raise CapiDisabledError("CAPI disabled (CAPI_ENABLED=false — audit-only mode)")
    url = f"https://graph.facebook.com/v21.0/{dataset_id}/events"
    payload = {"data": [event], "access_token": access_token}
    if settings.CAPI_TEST_EVENT_CODE:
        payload["test_event_code"] = settings.CAPI_TEST_EVENT_CODE

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(url, json=payload)
        result = resp.json()
        if resp.status_code != 200:
            raise Exception(f"CAPI error {resp.status_code}: {result}")
        return result


# ── Full pipeline ────────────────────────────────────────────────────────────

async def resend_conversion(
    conv_id: int,
    db: Session,
    creds: "AccountCredentials | None" = None,
    account_id: str | None = None,
) -> dict:
    """
    Rebuild and re-send a previously-sent CAPI event with FRESH attribution
    (GHL contact + any newly-populated Stripe address). Reuses the original
    event_id so Meta merges the richer user_data into the existing event
    rather than counting it twice.

    Use case: backfilled GHL data after the original send. Without same
    event_id, this would over-count purchases.
    """
    if creds is None:
        from services.credential_resolver import resolve
        creds = resolve(account_id=account_id, db=db)

    dataset_id = creds.meta_capi_dataset_id or settings.META_CAPI_DATASET_ID
    capi_token = creds.meta_capi_access_token or settings.META_CAPI_ACCESS_TOKEN
    if not dataset_id or not capi_token:
        return {"status": "skipped", "reason": "CAPI credentials not configured"}

    conv = db.query(MatchedConversion).filter_by(id=conv_id).first()
    if not conv:
        return {"status": "not_found", "id": conv_id}
    if not conv.capi_event_id:
        return {"status": "skipped", "reason": "no event_id on record — original send never completed",
                "id": conv_id}

    # Re-fetch current GHL contact so we pick up address fields written since
    # the original send.
    from clients.ghl_client import get_all_contacts
    ghl_attribution: dict = {}
    if conv.ghl_contact_id:
        contacts = await get_all_contacts(creds=creds)
        ghl_contact = next((c for c in contacts if c.get("id") == conv.ghl_contact_id), None)
        if ghl_contact:
            # Re-fetch full record (list API omits address — see ghl_client.get_contact_detail)
            from clients.ghl_client import get_contact_detail
            full = await get_contact_detail(conv.ghl_contact_id, creds=creds)
            if full:
                ghl_attribution = extract_ghl_attribution(full)

    stripe_data = {
        "session_id": conv.stripe_session_id,
        "customer_id": conv.stripe_customer_id,
        "email": conv.stripe_email or "",
        "phone": conv.stripe_phone or "",
        "name": conv.stripe_name or "",
        "amount_cents": conv.amount_cents,
        "currency": conv.currency,
        "created_at": conv.stripe_created_at,
    }

    # conv.stripe_created_at comes back tz-naive from Postgres — match it.
    event_age_days = (datetime.utcnow() - conv.stripe_created_at).days
    if event_age_days > 90:
        return {"status": "too_old", "event_age_days": event_age_days, "id": conv_id}
    action_source = "physical_store" if event_age_days > 7 else "website"

    event, _ = build_capi_event(stripe_data, ghl_attribution, action_source, creds=creds)
    # CRITICAL: reuse the original event_id so Meta merges, not duplicates.
    event["event_id"] = conv.capi_event_id

    try:
        response = await send_to_meta_capi(event, dataset_id, capi_token)
        conv.capi_response = response
        conv.capi_sent_at = datetime.now(timezone.utc)
        db.commit()
        return {"status": "resent", "id": conv_id, "event_id": conv.capi_event_id,
                "user_data_keys": sorted(event.get("user_data", {}).keys())}
    except CapiDisabledError as e:
        return {"status": "skipped", "id": conv_id, "error": str(e)}
    except Exception as e:
        conv.capi_error = f"resend failed: {e}"
        db.commit()
        return {"status": "failed", "id": conv_id, "error": str(e)}


async def process_conversion(
    stripe_session: dict,
    db: Session,
    source: str = "webhook",
    creds: "AccountCredentials | None" = None,
    account_id: str | None = None,
) -> dict:
    """
    Full pipeline: extract → match GHL → build CAPI event → send → store.
    Safe to call without Stripe/CAPI credentials — stores record regardless.

    Credentials resolution:
      - If `creds` is passed, use them as-is.
      - Else if `account_id` is passed, resolve from AWS Secrets Manager.
      - Else, fall back to env (covers default/dev case only).
    """
    if creds is None:
        from services.credential_resolver import resolve
        creds = resolve(account_id=account_id, db=db)

    session_id = stripe_session.get("id") or stripe_session.get("session_id", "")

    # Deduplication
    existing = db.query(MatchedConversion).filter_by(stripe_session_id=session_id).first()
    if existing:
        logger.info(f"Duplicate Stripe session {session_id}, skipping")
        return {"status": "duplicate", "id": existing.id}

    # Extract Stripe fields
    stripe_data = _extract_stripe_data(stripe_session)

    # Fetch GHL contacts and run match cascade
    contacts = await get_all_contacts(creds=creds)
    match_result = await match_stripe_to_ghl(stripe_data, contacts, db)
    ghl_contact = match_result["ghl_contact"]

    ghl_attribution: dict = {}
    if ghl_contact:
        ghl_attribution = extract_ghl_attribution(ghl_contact)

    # Merge billing address from the Stripe Checkout Session. Stripe collects
    # this on paid (and most free) checkouts when the Payment Link requires
    # it. We only FILL blanks — never overwrite richer GHL data.
    stripe_addr = extract_stripe_address(stripe_session)
    for key, value in stripe_addr.items():
        if value and not ghl_attribution.get(key):
            ghl_attribution[key] = value

    # Push the new address back to GHL so the contact record stays in sync
    # (fixes the "GHL has email/phone but no city/state/zip" case we hit on
    # the historical backfill). Best-effort: log + continue on error.
    if ghl_contact and stripe_addr:
        await _sync_address_to_ghl(ghl_contact, stripe_addr, creds)

    # Merge attribution from Stripe's client_reference_id (set by Webflow head
    # snippet). These values came straight from the ad click URL and beat the
    # GHL-derived ones, which are reconstructed from form-submission referrers.
    crid_attribution = parse_client_reference_id(stripe_session.get("client_reference_id"))
    for key, value in crid_attribution.items():
        if value:
            ghl_attribution[key] = value

    # Build CAPI event
    event, event_id = build_capi_event(stripe_data, ghl_attribution, creds=creds)

    # Persist record before sending (ensures we track even if CAPI fails)
    record = MatchedConversion(
        stripe_session_id=stripe_data["session_id"],
        stripe_customer_id=stripe_data.get("customer_id"),
        stripe_email=stripe_data.get("email"),
        stripe_phone=stripe_data.get("phone"),
        stripe_name=stripe_data.get("name"),
        amount_cents=stripe_data["amount_cents"],
        currency=stripe_data["currency"],
        stripe_created_at=stripe_data["created_at"],
        ghl_contact_id=ghl_contact.get("id") if ghl_contact else None,
        ghl_email=ghl_attribution.get("email"),
        ghl_phone=ghl_attribution.get("phone"),
        ghl_name=(
            f"{ghl_attribution.get('first_name', '')} {ghl_attribution.get('last_name', '')}".strip()
            if ghl_contact else None
        ),
        ghl_fbclid=ghl_attribution.get("fbclid"),
        ghl_fbp=ghl_attribution.get("fbp"),
        ghl_utm_source=ghl_attribution.get("utm_source"),
        ghl_utm_medium=ghl_attribution.get("utm_medium"),
        ghl_utm_campaign=ghl_attribution.get("utm_campaign"),
        match_method=match_result["match_method"],
        match_score=match_result.get("match_score"),
        match_candidates=match_result.get("match_candidates"),
        capi_event_id=event_id,
        capi_status="pending",
        source=source,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    # Send to Meta CAPI (gated by credentials)
    dataset_id = (creds.meta_capi_dataset_id if creds else None) or settings.META_CAPI_DATASET_ID
    capi_token = (creds.meta_capi_access_token if creds else None) or settings.META_CAPI_ACCESS_TOKEN

    if not dataset_id or not capi_token:
        record.capi_status = "skipped"
        record.capi_error = "META_CAPI_DATASET_ID or META_CAPI_ACCESS_TOKEN not configured"
        db.commit()
        return {"status": "skipped", "id": record.id, "match": match_result["match_method"]}

    try:
        response = await send_to_meta_capi(event, dataset_id, capi_token)
        record.capi_status = "sent"
        record.capi_sent_at = datetime.now(timezone.utc)
        record.capi_response = response
        db.commit()
        logger.info(
            f"CAPI sent: {event_id} | match={match_result['match_method']} "
            f"| ${stripe_data['amount_cents']/100:.2f} "
            f"| fbclid={'yes' if ghl_attribution.get('fbclid') else 'no'}"
        )
        return {"status": "sent", "id": record.id, "match": match_result["match_method"]}

    except CapiDisabledError as e:
        record.capi_status = "skipped"
        record.capi_error = str(e)
        db.commit()
        return {"status": "skipped", "id": record.id, "match": match_result["match_method"]}
    except Exception as e:
        record.capi_status = "failed"
        record.capi_error = str(e)
        db.commit()
        logger.error(f"CAPI failed for {session_id}: {e}")
        return {"status": "failed", "id": record.id, "error": str(e)}


def _extract_stripe_data(session: dict) -> dict:
    """Normalize a Stripe checkout session or payment dict into a common shape."""
    customer_details = session.get("customer_details") or {}
    created = session.get("created") or session.get("stripe_created_at")
    if isinstance(created, (int, float)):
        created_dt = datetime.utcfromtimestamp(created)
    elif isinstance(created, datetime):
        created_dt = created
    else:
        created_dt = datetime.utcnow()

    return {
        "session_id": session.get("id") or session.get("session_id") or str(uuid.uuid4()),
        "customer_id": session.get("customer") or session.get("stripe_customer_id"),
        "email": (
            customer_details.get("email")
            or session.get("customer_email")
            or session.get("customer_email")
            or session.get("email")
            or ""
        ).lower().strip(),
        "phone": normalize_phone(
            customer_details.get("phone") or session.get("phone") or ""
        ),
        "name": (
            customer_details.get("name") or session.get("customer_name") or ""
        ).strip(),
        "amount_cents": session.get("amount_total") or session.get("amount_cents") or 0,
        "currency": (session.get("currency") or "usd").lower(),
        "created_at": created_dt,
    }
