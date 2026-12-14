"""Find negative keyword candidates in an n-gram analysis.

A phrase is flagged when it converts significantly worse than its group's
baseline conversion rate (one-sided binomial test, Benjamini-Hochberg false
discovery rate control across all tested phrases), or when it spent a multiple
of the target CPA without converting.

Flagged phrases get a status:

``negative``
    No conversions and a small share of traffic: safe to add as a negative.
``review``
    Still converts (fix bids, ad copy or landing page first), or carries too
    much of the group's traffic to exclude without a human look.
``covered``
    Every search term it would block is already blocked by other negatives in
    the list: ``free estimate`` is covered by ``free``, and ``toilet`` is
    covered when its only search terms were ``diy toilet repair`` and
    ``how to fix a running toilet``. The list stays short and no service word
    is excluded just because it appeared next to a bad one.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence

from .analysis import STOPWORDS, GroupAnalysis, Metrics, Phrase
from .stats import benjamini_hochberg, binom_cdf
from .tokenize import tokenize

__all__ = ["Candidate", "NegativeResult", "NegativeSettings", "STOPWORDS", "find_negatives"]

@dataclass
class NegativeSettings:
    #: Minimum clicks before a phrase is judged at all.
    min_clicks: float = 10.0
    #: Minimum distinct search terms containing the phrase.
    min_terms: int = 1
    #: False discovery rate for the statistical test (Benjamini-Hochberg).
    fdr: Optional[float] = 0.10
    #: If set, use this per-test p-value threshold instead of FDR control.
    alpha: Optional[float] = None
    #: Target cost per conversion; enables the "spent N x CPA, no conversions" rule.
    target_cpa: Optional[float] = None
    #: Multiple of the target CPA for that rule.
    cpa_multiple: float = 2.0
    #: Phrases carrying more than this share of the group's clicks go to review.
    max_share: float = 0.20
    #: Terms that must never be blocked (brand names, product names ...).
    protect: Sequence[str] = ()


@dataclass
class Candidate:
    phrase: Phrase
    status: str
    reasons: List[str]
    baseline_cvr: float
    expected_conversions: float
    p_value: Optional[float]
    q_value: Optional[float]
    click_share: float
    covered_by: Optional[str] = None


@dataclass
class NegativeResult:
    group: GroupAnalysis
    settings: NegativeSettings
    candidates: List[Candidate]
    #: Number of phrases that passed the minimum-data filters and were tested.
    tested: int
    #: Search terms the ``negative`` phrases would have blocked, and their totals.
    blocked_terms: int = 0
    blocked: Metrics = field(default_factory=Metrics)

    @property
    def negatives(self) -> List[Candidate]:
        return [c for c in self.candidates if c.status == "negative"]

    @property
    def review(self) -> List[Candidate]:
        return [c for c in self.candidates if c.status == "review"]

    @property
    def covered(self) -> List[Candidate]:
        return [c for c in self.candidates if c.status == "covered"]


def _contains(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    size = len(needle)
    if size == 0 or size > len(haystack):
        return False
    return any(list(haystack[i:i + size]) == list(needle) for i in range(len(haystack) - size + 1))


def _char_tokens(text: str) -> List[str]:
    return [t.text for t in tokenize(text, "char")]


def _is_protected(phrase: Phrase, protected: Sequence[Sequence[str]]) -> bool:
    tokens = _char_tokens(phrase.text)
    return any(_contains(tokens, p) or _contains(p, tokens) for p in protected)


def _round_conversions(value: float) -> int:
    # Data-driven attribution reports fractional conversions; round half up.
    return int(math.floor(value + 0.5))


def find_negatives(
    group: GroupAnalysis,
    settings: Optional[NegativeSettings] = None,
    prior: Optional[Mapping[str, float]] = None,
) -> NegativeResult:
    """Judge every phrase of ``group`` and return the flagged ones.

    ``prior`` breaks ties between candidates that block exactly the same search
    terms in this group (``師傅`` and ``徵才`` in ``冷氣師傅 徵才``): the
    candidate with the higher value wins. The CLI passes each phrase's
    conversion shortfall across the whole report, so the phrase that is bad
    everywhere is chosen over the one that is only bad here.
    """
    settings = settings or NegativeSettings()
    totals = group.totals
    baseline = totals.conversions / totals.clicks if totals.clicks else 0.0
    protected = [p for p in (_char_tokens(text) for text in settings.protect) if p]

    pool: List[Phrase] = []
    for phrase in group.phrases:
        if phrase.metrics.clicks < settings.min_clicks or phrase.terms < settings.min_terms:
            continue
        if phrase.size == 1 and phrase.texts[0] in STOPWORDS:
            continue
        if protected and _is_protected(phrase, protected):
            continue
        pool.append(phrase)

    p_values: Dict[str, float] = {}
    if baseline > 0:
        for phrase in pool:
            clicks = int(round(phrase.metrics.clicks))
            p_values[phrase.text] = binom_cdf(
                _round_conversions(phrase.metrics.conversions), clicks, baseline
            )
    q_values: Dict[str, float] = {}
    if settings.alpha is None and settings.fdr is not None and p_values:
        names = list(p_values)
        q_values = dict(zip(names, benjamini_hochberg([p_values[n] for n in names]), strict=True))

    candidates: List[Candidate] = []
    for phrase in pool:
        m = phrase.metrics
        conversions = _round_conversions(m.conversions)
        expected = m.clicks * baseline
        cvr = m.conversions / m.clicks if m.clicks else 0.0
        p_value = p_values.get(phrase.text)
        q_value = q_values.get(phrase.text)
        reasons: List[str] = []

        if p_value is not None and cvr < baseline:
            if settings.alpha is not None:
                significant = p_value <= settings.alpha
            elif settings.fdr is not None and q_value is not None:
                significant = q_value <= settings.fdr
            else:
                significant = False
            if significant:
                reasons.append(
                    f"{m.conversions:g} conv. where {expected:.1f} were expected "
                    f"(CVR {cvr:.2%} vs {baseline:.2%} baseline)"
                )
        if (
            settings.target_cpa
            and conversions == 0
            and m.cost >= settings.cpa_multiple * settings.target_cpa
        ):
            reasons.append(
                f"spent {m.cost:,.2f} without converting "
                f"(≥ {settings.cpa_multiple:g}× target CPA {settings.target_cpa:,.2f})"
            )
        if not reasons:
            continue

        share = m.clicks / totals.clicks if totals.clicks else 0.0
        if conversions > 0:
            status = "review"
            reasons.append("still converts: try bids, ad copy or the landing page before excluding")
        elif share > settings.max_share:
            status = "review"
            reasons.append(f"carries {share:.0%} of clicks: too broad to exclude without a look")
        else:
            status = "negative"
        candidates.append(
            Candidate(
                phrase=phrase,
                status=status,
                reasons=reasons,
                baseline_cvr=baseline,
                expected_conversions=expected,
                p_value=p_value,
                q_value=q_value,
                click_share=share,
            )
        )

    blocked_ids, blocked = _select_negatives(group, candidates, prior or {})

    order = {"negative": 0, "review": 1, "covered": 2}
    candidates.sort(key=lambda c: (order[c.status], -c.phrase.metrics.cost, c.phrase.text))
    return NegativeResult(
        group=group,
        settings=settings,
        candidates=candidates,
        tested=len(pool),
        blocked_terms=len(blocked_ids),
        blocked=blocked,
    )


def _select_negatives(
    group: GroupAnalysis, candidates: Sequence[Candidate], prior: Mapping[str, float]
):
    """Greedy set cover over search terms.

    Repeatedly accept the negative that blocks the most not-yet-blocked cost;
    a negative that would block nothing new is marked ``covered``.
    """
    pending = [c for c in candidates if c.status == "negative"]
    blocked_ids: set = set()
    accepted: List[Candidate] = []

    def marginal(cand: Candidate):
        new = [i for i in cand.phrase.term_ids if i not in blocked_ids]
        cost = sum(group.terms[i].metrics.cost for i in new)
        clicks = sum(group.terms[i].metrics.clicks for i in new)
        return len(new), cost, clicks

    while pending:
        scored = [(marginal(c), c) for c in pending]
        (count, _, _), best = max(
            scored,
            key=lambda item: (
                item[0][1],
                item[0][2],
                prior.get(item[1].phrase.text, 0.0),
                item[1].phrase.terms,
                item[1].phrase.size,
                item[1].phrase.text,
            ),
        )
        if count == 0:
            break
        accepted.append(best)
        blocked_ids.update(best.phrase.term_ids)
        pending.remove(best)

    for cand in pending:
        cand.status = "covered"
        terms = set(cand.phrase.term_ids)
        cand.covered_by = ", ".join(
            a.phrase.text for a in accepted if terms & set(a.phrase.term_ids)
        )

    blocked = Metrics()
    for term_id in blocked_ids:
        blocked.add(group.terms[term_id].metrics)
    return blocked_ids, blocked
