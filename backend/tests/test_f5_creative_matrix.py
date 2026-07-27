"""F5: creative ↔ audience matrix."""
from services.creative_matrix import build_matrix
from tests.factories import make_adset_audience, make_creative, make_perf


def test_matrix_groups_perf_by_creative_and_audience(db):
    # Two creatives, two audiences, four adsets
    make_creative(db, creative_id="cr-A", ad_id="ad-1", name="Video A")
    make_creative(db, creative_id="cr-B", ad_id="ad-2", name="Carousel B", format="carousel")

    make_adset_audience(db, adset_id="adset-1", audience_id="aud-X")
    make_adset_audience(db, adset_id="adset-2", audience_id="aud-Y")

    # ad-1 in adset-1 → audience X
    make_perf(db, ad_id="ad-1", adset_id="adset-1", date_start="2026-05-01",
              spend=100, conversion_value=500, clicks=10, impressions=1000)
    # ad-2 in adset-2 → audience Y
    make_perf(db, ad_id="ad-2", adset_id="adset-2", date_start="2026-05-01",
              spend=50, conversion_value=100, clicks=5, impressions=500)

    out = build_matrix(db, "test-acct", "2026-05-01", "2026-05-31")

    cell_AX = out["cells"]["cr-A"]["aud-X"]
    cell_BY = out["cells"]["cr-B"]["aud-Y"]

    assert cell_AX["spend"] == 100.0
    assert cell_AX["roas"] == 5.0
    assert cell_BY["spend"] == 50.0
    assert cell_BY["roas"] == 2.0

    # cr-B should NOT appear under aud-X
    assert "aud-X" not in out["cells"].get("cr-B", {})


def test_multi_audience_adset_flagged_as_caveat(db):
    make_creative(db, creative_id="cr-A", ad_id="ad-1")
    make_adset_audience(db, adset_id="adset-1", audience_id="aud-X")
    make_adset_audience(db, adset_id="adset-1", audience_id="aud-Y")
    make_perf(db, ad_id="ad-1", adset_id="adset-1", date_start="2026-05-01",
              spend=100, conversion_value=200)

    out = build_matrix(db, "test-acct", "2026-05-01", "2026-05-31")
    assert "adset-1" in out["caveats"]["multi_audience_adsets"]
    # Spend appears in both cells
    assert out["cells"]["cr-A"]["aud-X"]["spend"] == 100.0
    assert out["cells"]["cr-A"]["aud-Y"]["spend"] == 100.0
