"""F6: anomaly detector — WoW comparisons."""
from datetime import date, timedelta

import pytest

from services.anomaly_detector import detect_anomalies
from tests.factories import make_perf


def _seed_two_weeks(db, *, adset_id, prev_spend, prev_conv, curr_spend, curr_conv,
                    reach_prev=10_000, reach_curr=10_000, impressions=20_000):
    today = date.today()
    # Previous 7d
    for i in range(7):
        d = (today - timedelta(days=7 + i)).isoformat()
        make_perf(db, ad_id=f"{adset_id}-ad", adset_id=adset_id, date_start=d,
                  spend=prev_spend / 7, conversions=prev_conv // 7 if prev_conv else 0,
                  conversion_value=(prev_conv // 7 * 50) if prev_conv else 0,
                  reach=reach_prev // 7, impressions=impressions // 7,
                  campaign_id="camp-1", campaign_name="Campaign 1")
    for i in range(7):
        d = (today - timedelta(days=i)).isoformat()
        make_perf(db, ad_id=f"{adset_id}-ad-curr-{i}", adset_id=adset_id, date_start=d,
                  spend=curr_spend / 7, conversions=curr_conv // 7 if curr_conv else 0,
                  conversion_value=(curr_conv // 7 * 50) if curr_conv else 0,
                  reach=reach_curr // 7, impressions=impressions // 7,
                  campaign_id="camp-1", campaign_name="Campaign 1")


def test_cpl_spike_fires(db):
    # Numbers chosen to divide evenly by 7 (helper uses floor-div per day).
    # prev: $700 / 70 conv = $10 CPL ; curr: $700 / 14 conv = $50 CPL (+400%)
    _seed_two_weeks(db, adset_id="adset-spike",
                    prev_spend=700, prev_conv=70,
                    curr_spend=700, curr_conv=14)

    result = detect_anomalies("test-acct", db)
    rules = {a["rule"] for a in result["anomalies"]}
    assert "cpl_spike" in rules
    cpl_alert = next(a for a in result["anomalies"] if a["rule"] == "cpl_spike")
    assert cpl_alert["severity"] == "critical"  # >50% change


def test_frequency_high_fires(db):
    # Frequency = impressions / reach. 28000 / 7000 = 4.0 (over 3.5)
    # spend $700 keeps us above MIN_SPEND_USD.
    _seed_two_weeks(db, adset_id="adset-freq",
                    prev_spend=700, prev_conv=70,
                    curr_spend=700, curr_conv=70,
                    reach_prev=7000, reach_curr=7000, impressions=28_000)

    result = detect_anomalies("test-acct", db)
    rules = {a["rule"] for a in result["anomalies"]}
    assert "frequency_high" in rules


def test_low_spend_adsets_suppressed(db):
    # $10 spend → below MIN_SPEND_USD ($50) → suppressed
    _seed_two_weeks(db, adset_id="adset-tiny",
                    prev_spend=10, prev_conv=1,
                    curr_spend=10, curr_conv=0)
    result = detect_anomalies("test-acct", db)
    for a in result["anomalies"]:
        assert a["entity_id"] != "adset-tiny"
