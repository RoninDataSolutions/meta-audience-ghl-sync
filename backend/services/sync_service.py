import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from clients import ghl_client, meta_client
from models import SyncConfig, SyncRun, SyncContact, SyncStatus
from services.hasher import prepare_contact_row
from services.normalizer import normalize_and_stats
from services import email_service

if TYPE_CHECKING:
    from services.credential_resolver import AccountCredentials

logger = logging.getLogger(__name__)

# Track if a sync is currently running
_running_sync_id: int | None = None


def is_sync_running() -> bool:
    return _running_sync_id is not None


def get_running_sync_id() -> int | None:
    return _running_sync_id


async def run_sync(
    config_id: int,
    db: Session,
    skip_email: bool = False,
    creds: "AccountCredentials | None" = None,
) -> None:
    """Execute the full sync workflow."""
    global _running_sync_id

    run = SyncRun(config_id=config_id, status=SyncStatus.RUNNING)
    db.add(run)
    db.commit()
    db.refresh(run)
    _running_sync_id = run.id

    try:
        config = db.query(SyncConfig).filter(SyncConfig.id == config_id).first()
        if not config:
            raise ValueError(f"Config {config_id} not found")

        # Resolve credentials if not provided
        if creds is None:
            from services.credential_resolver import resolve
            creds = resolve(config.meta_ad_account_id, db)

        logger.info(f"Starting sync run {run.id}, LTV field: {config.ghl_ltv_field_name}")

        # Step 1: Fetch all contacts from GHL
        logger.info("Step 1: Fetching all contacts from GHL...")
        all_contacts = await ghl_client.get_all_contacts(creds=creds)
        if not all_contacts:
            raise ValueError("No contacts found in GHL location")

        contacts = [c for c in all_contacts if c.get("email") or c.get("phone")]
        skipped = len(all_contacts) - len(contacts)
        if skipped:
            logger.info(f"Skipped {skipped} contacts with no email or phone (unidentifiable by Meta)")

        # Step 2: Extract LTV values
        logger.info("Step 2: Extracting LTV values...")
        custom_fields = await ghl_client.get_custom_fields(creds=creds)
        ltv_field_uuid = _resolve_ltv_field_uuid(custom_fields, config.ghl_ltv_field_key)
        logger.info(f"Resolved LTV field '{config.ghl_ltv_field_key}' → UUID '{ltv_field_uuid}'")

        ltv_values = []
        for c in contacts:
            ltv_values.append(_extract_ltv(c, ltv_field_uuid) or 0.0)

        nonzero_count = sum(1 for v in ltv_values if v > 0)
        logger.info(f"{nonzero_count}/{len(contacts)} contacts have non-zero LTV values; remainder uploaded with LTV=0")

        run.contacts_processed = len(contacts)
        db.commit()

        # Step 3: Normalize via Claude
        logger.info("Step 3: Normalizing LTV values via Claude API...")
        percentiles, norm_stats = normalize_and_stats(ltv_values)

        # Step 4: Hash PII and prepare rows
        logger.info("Step 4: Preparing contact data (hashing PII)...")
        schema = ["EMAIL", "PHONE", "FN", "LN", "CT", "ST", "ZIP", "COUNTRY", "LOOKALIKE_VALUE"]
        rows = [
            prepare_contact_row(contact, pct)
            for contact, pct in zip(contacts, percentiles)
        ]

        # Step 5: Get or create Meta Custom Audience
        audience_name = "GHL-HighValue"

        # Priority: config-pinned ID > last successful run ID > create new
        candidate_audience_id = config.meta_audience_id or (
            db.query(SyncRun)
            .filter(SyncRun.config_id == config_id, SyncRun.meta_audience_id.isnot(None))
            .order_by(SyncRun.id.desc())
            .first() or type("", (), {"meta_audience_id": None})()
        ).meta_audience_id

        if candidate_audience_id and await meta_client.audience_exists(candidate_audience_id, creds=creds):
            logger.info(f"Step 5: Reusing existing Meta Audience ID {candidate_audience_id}")
            audience = {"id": candidate_audience_id, "name": audience_name}
        else:
            if candidate_audience_id:
                logger.warning(f"Step 5: Audience {candidate_audience_id} no longer exists in Meta, creating new one")
            else:
                logger.info(f"Step 5: Creating new Meta Custom Audience: {audience_name}")
            audience = await meta_client.create_custom_audience(
                name=audience_name,
                description="GHL high-value contacts synced via LTV normalization",
                creds=creds,
            )

        # Step 6: Upload contacts in batches
        logger.info("Step 6: Uploading contacts to Meta...")
        upload_result = await meta_client.upload_users(audience["id"], schema, rows, creds=creds)

        # Step 7: Get or create Lookalike Audience
        lookalike_name = f"{audience_name}-LAL-1%"
        candidate_lookalike_id = config.meta_lookalike_id or None
        if candidate_lookalike_id and await meta_client.audience_exists(candidate_lookalike_id, creds=creds):
            logger.info(f"Step 7: Reusing existing Lookalike Audience ID {candidate_lookalike_id}")
            lookalike = {"id": candidate_lookalike_id, "name": lookalike_name}
        else:
            if candidate_lookalike_id:
                logger.warning(f"Step 7: Lookalike {candidate_lookalike_id} no longer exists in Meta, creating new one")
            else:
                logger.info(f"Step 7: Creating Lookalike Audience: {lookalike_name}")
            lookalike = await meta_client.create_lookalike_audience(
                origin_audience_id=audience["id"],
                name=lookalike_name,
                creds=creds,
            )

        # Step 8: Update sync run record
        run.status = SyncStatus.SUCCESS
        run.completed_at = datetime.now(timezone.utc)
        run.contacts_processed = len(contacts)
        run.contacts_matched = upload_result.get("num_received", 0)
        run.meta_audience_id = audience["id"]
        run.meta_audience_name = audience["name"]
        run.meta_lookalike_id = lookalike["id"]
        run.meta_lookalike_name = lookalike["name"]
        run.normalization_stats = norm_stats
        db.commit()

        # Step 9: Store contact details
        logger.info("Step 9: Storing contact details...")
        for contact, raw_ltv, pct in zip(contacts, ltv_values, percentiles):
            sc = SyncContact(
                sync_run_id=run.id,
                ghl_contact_id=contact.get("id", ""),
                email=contact.get("email"),
                phone=contact.get("phone"),
                first_name=contact.get("firstName"),
                last_name=contact.get("lastName"),
                raw_ltv=Decimal(str(raw_ltv)),
                normalized_value=pct,
                meta_matched=True,
            )
            db.add(sc)
        db.commit()

        # Step 10: Send success email (skipped when scheduler sends combined email)
        if not skip_email:
            logger.info("Step 10: Sending success email...")
            try:
                email_service.send_success_email(run)
            except Exception as e:
                logger.error(f"Failed to send success email: {e}")

        logger.info(f"Sync run {run.id} completed successfully!")

    except Exception as e:
        logger.error(f"Sync run {run.id} failed: {e}", exc_info=True)
        run.status = SyncStatus.FAILED
        run.error_message = str(e)
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

        try:
            email_service.send_failure_email(run, str(e))
        except Exception as email_err:
            logger.error(f"Failed to send failure email: {email_err}")

    finally:
        _running_sync_id = None


def _resolve_ltv_field_uuid(custom_fields: list[dict], field_key: str) -> str:
    """Resolve a GHL fieldKey or UUID to the field's UUID.

    Raises ValueError if the field is not found — meaning the LTV custom field
    configured in settings does not exist in the GHL location.
    """
    for cf in custom_fields:
        if cf.get("fieldKey") == field_key or cf.get("id") == field_key:
            uuid = cf.get("id")
            if uuid:
                return uuid
    raise ValueError(
        f"LTV custom field '{field_key}' not found in GHL location. "
        f"Available fields: {[f.get('fieldKey') for f in custom_fields]}"
    )


def _extract_ltv(contact: dict, field_uuid: str) -> float | None:
    """Extract LTV value from contact's customFields list by UUID."""
    for cf in contact.get("customFields", []):
        if cf.get("id") == field_uuid:
            try:
                return float(cf.get("value") or 0)
            except (ValueError, TypeError):
                return None
    return None
