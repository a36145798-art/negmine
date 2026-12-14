import pytest

from negmine.analysis import analyze
from negmine.report import SearchTermRow, load_report


def row(term, clicks=10, cost=10.0, conv=0.0, campaign="", ad_group=""):
    return SearchTermRow(term=term, clicks=clicks, impressions=clicks * 10, cost=cost,
                         conversions=conv, campaign=campaign, ad_group=ad_group)


def phrases(group):
    return {p.text: p for p in group.phrases}


def test_metrics_are_credited_to_every_ngram():
    (group,) = analyze([row("free estimate", 10, 20), row("free quote", 5, 8)])
    free = phrases(group)["free"]
    assert free.terms == 2
    assert free.metrics.clicks == 15
    assert free.metrics.cost == pytest.approx(28)


def test_duplicate_rows_are_merged():
    (group,) = analyze([row("Plumber", 5), row("plumber", 7)])
    assert len(group.terms) == 1
    assert group.totals.clicks == 12


def test_consolidation_extends_to_shared_phrase():
    (group,) = analyze([row("how to fix a leaky faucet"), row("how to fix a running toilet")])
    result = phrases(group)
    assert "how to fix" in result
    # never ends on a function word, never shrinks to a fragment
    assert "how to fix a" not in result and "fix" not in result and "to fix" not in result


def test_consolidation_rebuilds_chinese_words():
    (group,) = analyze([row("冷氣清洗 價格"), row("冷氣清洗推薦"), row("冷氣維修")])
    result = phrases(group)
    assert result["冷氣清洗"].terms == 2
    assert result["冷氣"].terms == 3
    assert "氣清" not in result and "冷氣清" not in result


def test_consolidation_can_be_disabled():
    (group,) = analyze([row("冷氣清洗 價格"), row("冷氣清洗推薦")], consolidate=False)
    assert "氣清" in phrases(group)


def test_group_by_campaign(en_report):
    groups = analyze(load_report(en_report).rows, by="campaign")
    assert {g.campaign for g in groups} == {"Plumbing - Repairs", "Water Heaters", "Brand"}
    assert sum(g.totals.clicks for g in groups) == 4935


def test_group_by_needs_campaign_column():
    with pytest.raises(ValueError, match="Campaign"):
        analyze([row("x")], by="campaign")
