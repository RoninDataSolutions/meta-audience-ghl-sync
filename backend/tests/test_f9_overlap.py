"""F9: audience overlap."""
from services.audience_overlap import pairwise_overlap
from tests.factories import (
    make_adset_audience,
    make_perf,
    make_sync_run_with_contacts,
)


def test_jaccard_matches_known_overlap(db):
    make_sync_run_with_contacts(db, meta_audience_id="aud-1", ghl_contact_ids=["a", "b", "c", "d"])
    make_sync_run_with_contacts(db, meta_audience_id="aud-2", ghl_contact_ids=["c", "d", "e", "f"])
    make_sync_run_with_contacts(db, meta_audience_id="aud-3", ghl_contact_ids=["x", "y", "z"])

    out = pairwise_overlap(None, db)
    pairs = {(p["a"], p["b"]): p for p in out["pairs"]}

    # aud-1 vs aud-2: |{c,d}| / |{a,b,c,d,e,f}| = 2/6 ≈ 0.333
    key = ("aud-1", "aud-2") if ("aud-1", "aud-2") in pairs else ("aud-2", "aud-1")
    assert abs(pairs[key]["jaccard"] - 0.3333) < 0.001
    assert pairs[key]["intersection"] == 2
    assert pairs[key]["union"] == 6

    # aud-1 vs aud-3: no overlap
    key13 = ("aud-1", "aud-3") if ("aud-1", "aud-3") in pairs else ("aud-3", "aud-1")
    assert pairs[key13]["jaccard"] == 0


def test_weighted_overlap_uses_spend(db):
    make_sync_run_with_contacts(db, meta_audience_id="aud-1", ghl_contact_ids=["a", "b"])
    make_sync_run_with_contacts(db, meta_audience_id="aud-2", ghl_contact_ids=["a", "b"])
    make_adset_audience(db, adset_id="as-1", audience_id="aud-1")
    make_adset_audience(db, adset_id="as-2", audience_id="aud-2")
    make_perf(db, ad_id="ad-1", adset_id="as-1", date_start="2026-05-10", spend=100)
    make_perf(db, ad_id="ad-2", adset_id="as-2", date_start="2026-05-10", spend=200)

    out = pairwise_overlap(None, db)
    assert len(out["pairs"]) == 1
    p = out["pairs"][0]
    assert p["jaccard"] == 1.0  # identical members
    # weighted_overlap = jaccard * (spend_a + spend_b) = 1.0 * 300 = 300
    assert p["weighted_overlap"] == 300.0


def test_min_jaccard_filters_pairs(db):
    make_sync_run_with_contacts(db, meta_audience_id="aud-1", ghl_contact_ids=["a", "b", "c"])
    make_sync_run_with_contacts(db, meta_audience_id="aud-2", ghl_contact_ids=["c", "d", "e"])

    out_unfiltered = pairwise_overlap(None, db, min_jaccard=0.0)
    out_filtered = pairwise_overlap(None, db, min_jaccard=0.5)
    assert len(out_unfiltered["pairs"]) == 1
    assert len(out_filtered["pairs"]) == 0  # 1/5 < 0.5
