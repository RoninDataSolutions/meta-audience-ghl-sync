"""F1: pure-function tests for Meta Insights normalization."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from services.meta_insights import (
    _audience_ids_from_targeting,
    _breakdown_key,
    _normalize_perf_row,
    _sum_action,
    _to_decimal,
    _to_int,
)


class TestActionSums:
    def test_sums_only_conversion_action_types(self):
        actions = [
            {"action_type": "purchase", "value": "42.50"},
            {"action_type": "link_click", "value": "999"},  # not a conversion type
            {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "10.00"},
        ]
        assert _sum_action(actions) == Decimal("52.50")

    def test_handles_empty(self):
        assert _sum_action(None) == Decimal("0")
        assert _sum_action([]) == Decimal("0")


class TestNormalizeRow:
    def test_basic_row_with_purchase(self):
        raw = {
            "campaign_id": "c1", "campaign_name": "C1",
            "adset_id": "as1", "adset_name": "AS1",
            "ad_id": "a1", "ad_name": "A1",
            "date_start": "2026-05-01", "date_stop": "2026-05-01",
            "spend": "100.00", "impressions": "10000", "reach": "8000",
            "frequency": "1.25", "clicks": "200",
            "ctr": "0.02", "cpm": "10.00", "cpc": "0.50",
            "actions": [{"action_type": "purchase", "value": "5"}],
            "action_values": [{"action_type": "purchase", "value": "500.00"}],
        }
        out = _normalize_perf_row(raw, "acct-1", breakdowns=None)
        assert out["account_id"] == "acct-1"
        assert out["spend"] == Decimal("100.00")
        assert out["conversions"] == 5
        assert out["conversion_value"] == Decimal("500.00")
        # ROAS = 500/100 = 5
        assert out["roas"] == Decimal("5.00")
        assert out["breakdown_key"] == ""

    def test_zero_spend_yields_null_roas(self):
        raw = {"date_start": "2026-05-01", "date_stop": "2026-05-01", "spend": "0"}
        out = _normalize_perf_row(raw, "acct-1", breakdowns=None)
        assert out["roas"] is None


class TestBreakdownKey:
    def test_no_breakdowns_empty_string(self):
        assert _breakdown_key({"region": "CA"}, None) == ""

    def test_single_breakdown(self):
        assert _breakdown_key({"region": "CA"}, ["region"]) == "region:CA"

    def test_multi_breakdown_pipe_joined(self):
        key = _breakdown_key({"age": "25-34", "gender": "female"}, ["age", "gender"])
        assert key == "age:25-34|gender:female"


class TestTargetingExtraction:
    def test_extracts_included_and_excluded(self):
        targeting = {
            "custom_audiences": [{"id": "a1"}, {"id": "a2"}],
            "excluded_custom_audiences": [{"id": "x1"}],
        }
        inc, exc = _audience_ids_from_targeting(targeting)
        assert inc == ["a1", "a2"]
        assert exc == ["x1"]

    def test_handles_missing_keys(self):
        assert _audience_ids_from_targeting({}) == ([], [])
        assert _audience_ids_from_targeting(None) == ([], [])
