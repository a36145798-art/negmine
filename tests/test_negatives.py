from negmine.analysis import analyze
from negmine.negatives import NegativeSettings, find_negatives
from negmine.report import SearchTermRow, load_report


def run(path, **settings):
    (group,) = analyze(load_report(path).rows)
    return find_negatives(group, NegativeSettings(**settings))


def by_status(result, status):
    return {c.phrase.text for c in result.candidates if c.status == status}


def test_english_example(en_report):
    result = run(en_report, protect=["acme"])
    negatives = by_status(result, "negative")
    assert {"jobs", "how to fix", "diy", "plumber salary"} <= negatives
    # service words explained by other negatives are not excluded
    assert "toilet" in by_status(result, "covered")
    # still converting -> review, not negative
    assert "how to" in by_status(result, "review")
    for cand in result.negatives:
        assert round(cand.phrase.metrics.conversions) == 0
    assert result.blocked.conversions == 0
    assert result.blocked.cost > 0


def test_chinese_example(zh_report):
    result = run(zh_report, protect=["範例冷氣"])
    negatives = by_status(result, "negative")
    assert {"二手", "教學", "徵才", "遙控器", "冷氣清潔劑"} <= negatives
    assert "冷氣清洗" not in negatives


def test_protected_terms_are_never_flagged(en_report):
    result = run(en_report, protect=["plumber"])
    for cand in result.candidates:
        assert "plumber" not in cand.phrase.text.split()


def test_fdr_is_stricter_than_plain_alpha(en_report):
    fdr = run(en_report, fdr=0.01)
    plain = run(en_report, fdr=None, alpha=0.05)
    assert len(fdr.candidates) <= len(plain.candidates)


def test_target_cpa_rule_without_conversion_data():
    rows = [SearchTermRow(term="free stuff", clicks=30, cost=100.0),
            SearchTermRow(term="paid service", clicks=300, cost=900.0)]
    (group,) = analyze(rows)
    assert not find_negatives(group).candidates  # no conversions -> no statistics
    result = find_negatives(group, NegativeSettings(target_cpa=40))
    assert [c.phrase.text for c in result.negatives] == ["free stuff"]


def test_high_share_goes_to_review():
    rows = [SearchTermRow(term="widget", clicks=900, cost=900.0, conversions=0),
            SearchTermRow(term="gadget", clicks=100, cost=100.0, conversions=40)]
    (group,) = analyze(rows)
    result = find_negatives(group)
    assert {c.phrase.text: c.status for c in result.candidates} == {"widget": "review"}


def test_prior_breaks_exact_ties():
    # 甲乙 and 丙丁 always appear together but cannot be merged across the space,
    # so the group's own data cannot tell them apart.
    rows = [SearchTermRow(term="甲乙 丙丁", clicks=60, cost=60.0),
            SearchTermRow(term="好的", clicks=600, cost=600.0, conversions=60)]
    (group,) = analyze(rows)
    for favored, other in (("甲乙", "丙丁"), ("丙丁", "甲乙")):
        result = find_negatives(group, prior={favored: 1.0})
        status = {c.phrase.text: c.status for c in result.candidates}
        assert status == {favored: "negative", other: "covered"}
