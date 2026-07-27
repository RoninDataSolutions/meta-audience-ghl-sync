"""
Parser for Stripe's client_reference_id (set by Webflow head snippet).
Tolerates garbage — never raises, so a malformed value can't kill the webhook.
"""
from services.conversion_tracker import parse_client_reference_id


def test_basic_pair():
    out = parse_client_reference_id("fbclid~AbC123")
    assert out == {"fbclid": "AbC123"}


def test_multiple_pipe_separated_pairs():
    out = parse_client_reference_id("fbclid~AbC|utm_source~ig|utm_campaign~spring_yogi")
    assert out == {
        "fbclid": "AbC",
        "utm_source": "ig",
        "utm_campaign": "spring_yogi",
    }


def test_url_encoded_values_decoded():
    # Webflow snippet runs encodeURIComponent
    out = parse_client_reference_id("utm_campaign~spring%20yogi%20ad")
    assert out["utm_campaign"] == "spring yogi ad"


def test_empty_or_none():
    assert parse_client_reference_id(None) == {}
    assert parse_client_reference_id("") == {}
    assert parse_client_reference_id("   ") == {}


def test_malformed_segments_are_dropped_not_raised():
    out = parse_client_reference_id("fbclid~AbC|garbage_with_no_tilde|utm_source~ig||~no_key|empty_val~")
    assert out == {"fbclid": "AbC", "utm_source": "ig"}


def test_keys_lowercased():
    out = parse_client_reference_id("FBCLID~AbC|UTM_Source~ig")
    assert out == {"fbclid": "AbC", "utm_source": "ig"}


def test_oversized_values_capped():
    big = "x" * 1000
    out = parse_client_reference_id(f"fbclid~{big}")
    assert len(out["fbclid"]) == 500


def test_non_string_input():
    assert parse_client_reference_id(12345) == {}
    assert parse_client_reference_id({"fbclid": "AbC"}) == {}
    assert parse_client_reference_id(["fbclid~AbC"]) == {}
