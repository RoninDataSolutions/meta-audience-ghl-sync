"""
_sync_address_to_ghl — only PUTs the fields GHL is missing, never overwrites
richer data, never raises on GHL errors.

Mocks api.ghl_client.update_contact so no network calls happen.
"""
import pytest

from services import conversion_tracker


@pytest.fixture
def captured(monkeypatch):
    """Capture the (contact_id, fields) tuple update_contact was called with."""
    calls: list[tuple] = []

    async def fake_update(contact_id, fields, creds=None):
        calls.append((contact_id, fields))
        return {"id": contact_id, **fields}

    monkeypatch.setattr("clients.ghl_client.update_contact", fake_update)
    return calls


@pytest.mark.asyncio
async def test_writes_only_missing_fields(captured):
    ghl_contact = {"id": "c1", "city": "Existing", "state": None, "postalCode": None}
    stripe_addr = {"city": "NEW", "state": "CA", "zip": "94040", "country": "US"}

    await conversion_tracker._sync_address_to_ghl(ghl_contact, stripe_addr, creds=None)

    assert len(captured) == 1
    cid, fields = captured[0]
    assert cid == "c1"
    # city was already set on GHL → not overwritten
    assert "city" not in fields
    # state/zip/country were missing → written. zip mapped to postalCode.
    assert fields == {"state": "CA", "postalCode": "94040", "country": "US"}


@pytest.mark.asyncio
async def test_zip_maps_to_postalCode(captured):
    """Stripe field is `zip`, GHL field is `postalCode`. Mapping must happen."""
    await conversion_tracker._sync_address_to_ghl(
        {"id": "c2"}, {"zip": "12345"}, creds=None,
    )
    assert captured[0][1] == {"postalCode": "12345"}


@pytest.mark.asyncio
async def test_noop_when_ghl_already_complete(captured):
    ghl_contact = {
        "id": "c3", "city": "X", "state": "Y", "postalCode": "Z", "country": "US",
    }
    stripe_addr = {"city": "A", "state": "B", "zip": "C", "country": "DE"}

    await conversion_tracker._sync_address_to_ghl(ghl_contact, stripe_addr, creds=None)

    # All fields already populated on GHL → no PUT issued.
    assert captured == []


@pytest.mark.asyncio
async def test_noop_when_stripe_addr_empty(captured):
    await conversion_tracker._sync_address_to_ghl({"id": "c4"}, {}, creds=None)
    assert captured == []


@pytest.mark.asyncio
async def test_ghl_error_is_swallowed(monkeypatch):
    """Failed GHL update must not break the CAPI pipeline. Log + continue."""
    async def boom(*args, **kwargs):
        raise RuntimeError("GHL 500")
    monkeypatch.setattr("clients.ghl_client.update_contact", boom)

    # Should not raise
    await conversion_tracker._sync_address_to_ghl(
        {"id": "c5"}, {"city": "X"}, creds=None,
    )
