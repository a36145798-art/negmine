"""N-gram aggregation and phrase consolidation.

Every search term's metrics are credited to each distinct n-gram it contains,
so ``free`` collects the clicks, cost and conversions of ``free estimate``,
``free plumbing quote``, ``plumber free`` and so on. N-gram totals overlap and
do not add up to the account total; that is the point of the method.

Raw n-grams are then *consolidated*: an n-gram is extended left and right for
as long as every search term that contains it also contains the extension. The
result is the longest phrase the evidence supports, which

* removes duplicate rows with identical numbers (``leaky``, ``leaky faucet``
  when ``leaky`` never appears without ``faucet``), and
* turns character fragments of Chinese/Japanese text back into whole words
  (``氣清``, ``冷氣清``, ``冷氣清洗`` become ``冷氣清洗``) without a dictionary.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .report import SearchTermRow
from .tokenize import (
    Token,
    find_sequence,
    is_valid_span,
    iter_spans,
    join_span,
    normalize,
    tokenize,
)

__all__ = [
    "BY_CHOICES",
    "EDGE_STOPWORDS",
    "STOPWORDS",
    "GroupAnalysis",
    "Metrics",
    "Phrase",
    "Term",
    "analyze",
]

#: Ways to group the analysis.
BY_CHOICES = ("account", "campaign", "ad_group")

#: Words never suggested as negatives on their own.
STOPWORDS = frozenset(
    "a an and are as at be by for from how i in is it me my near of on or the to what "
    "where who why with you your".split()
)

#: Function words a phrase never starts or ends with ("fix a" is not a useful
#: n-gram; "how to fix" is). "how", "to", "near" and "me" are deliberately absent.
EDGE_STOPWORDS = frozenset("a an the and or of for in on at by with from is are my your".split())


@dataclass
class Metrics:
    impressions: float = 0.0
    clicks: float = 0.0
    cost: float = 0.0
    conversions: float = 0.0
    conv_value: float = 0.0

    def add(self, other: Metrics) -> None:
        self.impressions += other.impressions
        self.clicks += other.clicks
        self.cost += other.cost
        self.conversions += other.conversions
        self.conv_value += other.conv_value

    def copy(self) -> Metrics:
        return Metrics(self.impressions, self.clicks, self.cost, self.conversions, self.conv_value)

    @property
    def ctr(self) -> Optional[float]:
        return self.clicks / self.impressions if self.impressions else None

    @property
    def cpc(self) -> Optional[float]:
        return self.cost / self.clicks if self.clicks else None

    @property
    def cvr(self) -> Optional[float]:
        return self.conversions / self.clicks if self.clicks else None

    @property
    def cpa(self) -> Optional[float]:
        return self.cost / self.conversions if self.conversions else None

    @property
    def roas(self) -> Optional[float]:
        return self.conv_value / self.cost if self.cost else None


@dataclass
class Term:
    """A distinct search term within a group (duplicate rows are summed)."""

    text: str
    tokens: List[Token]
    metrics: Metrics


@dataclass
class Phrase:
    """An n-gram (after consolidation: the longest phrase its evidence supports)."""

    text: str
    texts: Tuple[str, ...]
    glue: Tuple[bool, ...]
    metrics: Metrics
    term_ids: List[int] = field(default_factory=list)

    @property
    def size(self) -> int:
        """Number of tokens (words, or characters for Han/kana text)."""
        return len(self.texts)

    @property
    def terms(self) -> int:
        """Number of distinct search terms that contain the phrase."""
        return len(self.term_ids)


@dataclass
class GroupAnalysis:
    """N-gram analysis of one group (the account, a campaign or an ad group)."""

    by: str
    campaign: str
    ad_group: str
    terms: List[Term]
    phrases: List[Phrase]
    totals: Metrics

    @property
    def label(self) -> str:
        if self.by == "account":
            return "Account"
        if self.by == "campaign":
            return self.campaign or "(no campaign)"
        return f"{self.campaign or '(no campaign)'} › {self.ad_group or '(no ad group)'}"


def _group_key(row: SearchTermRow, by: str) -> Tuple[str, str]:
    if by == "account":
        return ("", "")
    if by == "campaign":
        return (row.campaign, "")
    return (row.campaign, row.ad_group)


def _row_metrics(row: SearchTermRow) -> Metrics:
    return Metrics(row.impressions, row.clicks, row.cost, row.conversions, row.conv_value)


def _maximal_span(
    anchor: Sequence[Token],
    start: int,
    end: int,
    others: Sequence[Sequence[Token]],
) -> Tuple[int, int]:
    """Extend ``anchor[start:end]`` while every other term still contains it."""

    def shared(s: int, e: int) -> bool:
        texts = [t.text for t in anchor[s:e]]
        glue = [t.glued for t in anchor[s + 1:e]]
        return all(find_sequence(tokens, texts, glue) >= 0 for tokens in others)

    def crosses_gap(boundary: int) -> bool:
        # Never extend a character n-gram across a space.
        left, right = anchor[boundary - 1], anchor[boundary]
        return left.char and right.char and not right.glued

    def step_left(s: int, e: int) -> int:
        # Move past function words only if a content word follows them.
        k = s - 1
        while k >= 0 and not crosses_gap(k + 1) and shared(k, e):
            if anchor[k].text not in EDGE_STOPWORDS:
                return k
            k -= 1
        return s

    def step_right(s: int, e: int) -> int:
        k = e
        while k < len(anchor) and not crosses_gap(k) and shared(s, k + 1):
            if anchor[k].text not in EDGE_STOPWORDS:
                return k + 1
            k += 1
        return e

    s, e = start, end
    while True:
        moved = step_left(s, e)
        if moved == s:
            break
        s = moved
    while True:
        moved = step_right(s, e)
        if moved == e:
            break
        e = moved
    if is_valid_span(anchor, s, e):
        return s, e
    # A mixed word/character span may have stopped halfway through a run of
    # characters; fall back to the longest valid span that still covers the
    # original n-gram.
    best = (start, end)
    for s2 in range(s, start + 1):
        for e2 in range(e, end - 1, -1):
            if e2 - s2 > best[1] - best[0] and is_valid_span(anchor, s2, e2):
                best = (s2, e2)
    return best


def _analyze_group(
    by: str,
    key: Tuple[str, str],
    rows: Iterable[SearchTermRow],
    sizes: Sequence[int],
    segmenter: str,
    consolidate: bool,
    token_cache: Dict[str, List[Token]],
) -> GroupAnalysis:
    terms: List[Term] = []
    index: Dict[str, int] = {}
    totals = Metrics()
    for row in rows:
        metrics = _row_metrics(row)
        totals.add(metrics)
        norm = normalize(row.term)
        position = index.get(norm)
        if position is None:
            tokens = token_cache.get(norm)
            if tokens is None:
                tokens = tokenize(norm, segmenter)
                token_cache[norm] = tokens
            index[norm] = len(terms)
            terms.append(Term(text=" ".join(row.term.split()), tokens=tokens, metrics=metrics))
        else:
            terms[position].metrics.add(metrics)

    raw: Dict[str, Phrase] = {}
    for term_id, term in enumerate(terms):
        seen = set()
        tokens = term.tokens
        for start, end in iter_spans(tokens, sizes):
            if tokens[start].text in EDGE_STOPWORDS or tokens[end - 1].text in EDGE_STOPWORDS:
                continue
            text = join_span(tokens, start, end)
            if text in seen:
                continue
            seen.add(text)
            phrase = raw.get(text)
            if phrase is None:
                phrase = Phrase(
                    text=text,
                    texts=tuple(t.text for t in tokens[start:end]),
                    glue=tuple(t.glued for t in tokens[start + 1:end]),
                    metrics=Metrics(),
                )
                raw[text] = phrase
            phrase.metrics.add(term.metrics)
            phrase.term_ids.append(term_id)

    if consolidate:
        merged: Dict[str, Phrase] = {}
        for phrase in raw.values():
            anchor = terms[phrase.term_ids[0]].tokens
            start = find_sequence(anchor, phrase.texts, phrase.glue)
            end = start + phrase.size
            others = [terms[i].tokens for i in phrase.term_ids[1:]]
            s, e = _maximal_span(anchor, start, end, others)
            text = join_span(anchor, s, e)
            if text in merged:
                continue
            if (s, e) == (start, end):
                merged[text] = phrase
            else:
                merged[text] = Phrase(
                    text=text,
                    texts=tuple(t.text for t in anchor[s:e]),
                    glue=tuple(t.glued for t in anchor[s + 1:e]),
                    metrics=phrase.metrics.copy(),
                    term_ids=list(phrase.term_ids),
                )
        phrases = list(merged.values())
    else:
        phrases = list(raw.values())

    phrases.sort(key=lambda p: (-p.metrics.cost, -p.metrics.clicks, p.text))
    return GroupAnalysis(
        by=by, campaign=key[0], ad_group=key[1], terms=terms, phrases=phrases, totals=totals
    )


def analyze(
    rows: Sequence[SearchTermRow],
    *,
    sizes: Sequence[int] = (1, 2, 3),
    segmenter: str = "char",
    by: str = "account",
    consolidate: bool = True,
) -> List[GroupAnalysis]:
    """Build the n-gram table for each group.

    ``sizes`` are the raw n-gram lengths in tokens (words; characters for
    Han/kana text). Consolidated phrases can be longer.
    """
    by = by.replace("-", "_")
    if by not in BY_CHOICES:
        raise ValueError(f"by must be one of {', '.join(BY_CHOICES)}, not {by!r}")
    sizes = sorted({int(s) for s in sizes})
    if not sizes or sizes[0] < 1:
        raise ValueError("n-gram sizes must be positive integers")
    if by != "account" and rows and not any(r.campaign for r in rows):
        raise ValueError(f"grouping by {by} needs a Campaign column in the report")
    if by == "ad_group" and rows and not any(r.ad_group for r in rows):
        raise ValueError("grouping by ad_group needs an Ad group column in the report")

    groups: Dict[Tuple[str, str], List[SearchTermRow]] = {}
    for row in rows:
        groups.setdefault(_group_key(row, by), []).append(row)
    token_cache: Dict[str, List[Token]] = {}
    results = [
        _analyze_group(by, key, group_rows, sizes, segmenter, consolidate, token_cache)
        for key, group_rows in groups.items()
    ]
    results.sort(key=lambda g: (-g.totals.cost, g.campaign, g.ad_group))
    return results
