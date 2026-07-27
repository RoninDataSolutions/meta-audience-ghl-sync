"""Extractor for Stripe customer_details.address — no DB needed."""
from services.conversion_tracker import extract_stripe_address


def test_full_address():
    session = {
        "customer_details": {
            "address": {
                "city": "Mountain View", "state": "CA",
                "postal_code": "94040", "country": "US",
            }
        }
    }
    assert extract_stripe_address(session) == {
        "city": "Mountain View", "state": "CA",
        "zip": "94040", "country": "US",
    }


def test_renames_postal_code_to_zip():
    """The CAPI builder reads `zip` from ghl_attribution; Stripe uses `postal_code`."""
    out = extract_stripe_address({"customer_details": {"address": {"postal_code": "12345"}}})
    assert out == {"zip": "12345"}
    assert "postal_code" not in out


def test_empty_fields_omitted():
    session = {
        "customer_details": {
            "address": {"city": "Reno", "state": "", "postal_code": None, "country": "US"}
        }
    }
    # Empty/null fields dropped so dict.update() doesn't clobber existing GHL data
    assert extract_stripe_address(session) == {"city": "Reno", "country": "US"}


def test_missing_customer_details():
    assert extract_stripe_address({}) == {}
    assert extract_stripe_address({"customer_details": None}) == {}
    assert extract_stripe_address({"customer_details": {"address": None}}) == {}


def test_non_dict_input():
    assert extract_stripe_address(None) == {}
    assert extract_stripe_address("not a dict") == {}
    assert extract_stripe_address([1, 2, 3]) == {}


def test_strips_whitespace():
    out = extract_stripe_address({
        "customer_details": {"address": {"city": "  San Jose  ", "state": " CA "}}
    })
    assert out == {"city": "San Jose", "state": "CA"}
