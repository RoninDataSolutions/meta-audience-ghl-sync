"""
resend_conversion — reuses the original event_id so Meta merges richer
user_data into the existing event (no double-counting), and refuses to send
when guards aren't satisfied.
"""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from models import MatchedConversion
from services import conversion_tracker
from services.credential_resolver import AccountCredentials


def _make_conv(db, **overrides) -> MatchedConversion:
    defaults = dict(
        stripe_session_id="cs_test_123",
        stripe_email="user@example.com",
        amount_cents=5000,
        currency="usd",
        stripe_created_at=datetime.utcnow() - timedelta(days=3),
        ghl_contact_id="ghl_abc",
        capi_event_id="evt_cs_test_123_abcd1234",
        capi_status="sent",
        match_method="email",
        source="webhook",
    )
    defaults.update(overrides)
    row = MatchedConversion(**defaults)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _valid_creds() -> AccountCredentials:
    return AccountCredentials(
        meta_capi_dataset_id="ds_test",
        meta_capi_access_token="tok_test",
    )


@pytest.fixture
def fake_send(monkeypatch):
    """Capture send_to_meta_capi(event, dataset_id, token) and return {events_received: 1}."""
    captured: list[dict] = []

    async def fake(event, dataset_id, token):
        captured.append({"event": event, "dataset_id": dataset_id, "token": token})
        return {"events_received": 1}

    monkeypatch.setattr("services.conversion_tracker.send_to_meta_capi", fake)
    return captured


@pytest.fixture
def stub_ghl(monkeypatch):
    """Stub GHL fetches so resend_conversion doesn't hit the network."""
    async def fake_all_contacts(creds=None):
        return [{"id": "ghl_abc", "email": "user@example.com"}]

    async def fake_detail(contact_id, creds=None):
        # Returns the contact with full address — what resend reads for fresh state
        return {
            "id": contact_id,
            "email": "user@example.com",
            "firstName": "Test",
            "lastName": "User",
            "phone": "+15555550100",
            "city": "Mountain View",
            "state": "CA",
            "postalCode": "94040",
            "country": "US",
        }

    monkeypatch.setattr("clients.ghl_client.get_all_contacts", fake_all_contacts)
    monkeypatch.setattr("clients.ghl_client.get_contact_detail", fake_detail)


@pytest.mark.asyncio
async def test_reuses_original_event_id(db, fake_send, stub_ghl):
    """The key invariant — Meta dedupes on event_id."""
    conv = _make_conv(db)
    original_event_id = conv.capi_event_id

    result = await conversion_tracker.resend_conversion(
        conv.id, db, creds=_valid_creds(),
    )

    assert result["status"] == "resent"
    assert result["event_id"] == original_event_id
    assert len(fake_send) == 1
    assert fake_send[0]["event"]["event_id"] == original_event_id


@pytest.mark.asyncio
async def test_carries_enriched_user_data(db, fake_send, stub_ghl):
    """Resend should pick up city/state/zip from the refreshed GHL contact."""
    conv = _make_conv(db)
    await conversion_tracker.resend_conversion(conv.id, db, creds=_valid_creds())

    user_data = fake_send[0]["event"]["user_data"]
    # All these come from the fake_detail address fields
    assert "ct" in user_data  # city (hashed)
    assert "st" in user_data
    assert "zp" in user_data
    assert "country" in user_data


@pytest.mark.asyncio
async def test_refuses_when_no_event_id(db, fake_send, stub_ghl):
    """Original send never completed → nothing to merge into. Skip."""
    conv = _make_conv(db, capi_event_id=None, capi_status="failed")

    result = await conversion_tracker.resend_conversion(conv.id, db, creds=_valid_creds())

    assert result["status"] == "skipped"
    assert "no event_id" in result["reason"]
    assert fake_send == []


@pytest.mark.asyncio
async def test_refuses_when_too_old(db, fake_send, stub_ghl):
    """Meta hard limit is 90 days. Older events can't be updated."""
    conv = _make_conv(db, stripe_created_at=datetime.utcnow() - timedelta(days=120))

    result = await conversion_tracker.resend_conversion(conv.id, db, creds=_valid_creds())

    assert result["status"] == "too_old"
    assert result["event_age_days"] >= 90
    assert fake_send == []


@pytest.mark.asyncio
async def test_skips_when_capi_creds_missing(db, fake_send, stub_ghl, monkeypatch):
    """Empty creds + empty env settings → graceful skip, not crash."""
    monkeypatch.setattr("config.settings.META_CAPI_DATASET_ID", "")
    monkeypatch.setattr("config.settings.META_CAPI_ACCESS_TOKEN", "")
    empty_creds = AccountCredentials()  # all empty

    conv = _make_conv(db)
    result = await conversion_tracker.resend_conversion(conv.id, db, creds=empty_creds)

    assert result["status"] == "skipped"
    assert "CAPI credentials" in result["reason"]
    assert fake_send == []


@pytest.mark.asyncio
async def test_not_found(db, fake_send, stub_ghl):
    """Asking to resend a row that doesn't exist returns clean not_found."""
    result = await conversion_tracker.resend_conversion(999_999, db, creds=_valid_creds())
    assert result["status"] == "not_found"
    assert fake_send == []


@pytest.mark.asyncio
async def test_uses_website_action_source_for_fresh_event(db, fake_send, stub_ghl):
    """≤7 days → 'website'."""
    conv = _make_conv(db, stripe_created_at=datetime.utcnow() - timedelta(days=2))
    await conversion_tracker.resend_conversion(conv.id, db, creds=_valid_creds())
    assert fake_send[0]["event"]["action_source"] == "website"


@pytest.mark.asyncio
async def test_uses_physical_store_for_older_event(db, fake_send, stub_ghl):
    """8–90 days → 'physical_store' (Meta offline conversions)."""
    conv = _make_conv(db, stripe_created_at=datetime.utcnow() - timedelta(days=30))
    await conversion_tracker.resend_conversion(conv.id, db, creds=_valid_creds())
    assert fake_send[0]["event"]["action_source"] == "physical_store"
