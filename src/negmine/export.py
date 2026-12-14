"""Write analysis results: CSV tables, a Google Ads Editor import file,
a paste-ready keyword list and a Markdown summary.

CSV files are written as UTF-8 with a byte order mark so that spreadsheet apps
open Chinese, Japanese and Korean text correctly.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

from .analysis import STOPWORDS, GroupAnalysis, Metrics, Phrase
from .negatives import Candidate, NegativeResult

__all__ = [
    "MATCH_TYPES",
    "format_keyword",
    "render_summary",
    "write_editor_csv",
    "write_keyword_list",
    "write_negatives_csv",
    "write_ngrams_csv",
]

#: Match types for suggested negatives. Exact match is not offered: an exact
#: negative blocks a single query, which is not what n-gram mining finds.
MATCH_TYPES = ("phrase", "broad")
_ENCODING = "utf-8-sig"


def format_keyword(text: str, match: str = "phrase") -> str:
    """Keyword in Google Ads match-type syntax: ``"text"`` (phrase) or ``text`` (broad)."""
    if match == "phrase":
        return f'"{text}"'
    if match == "broad":
        return text
    raise ValueError(f"match must be one of {', '.join(MATCH_TYPES)}")


def _num(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return ""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.{digits}f}".rstrip("0").rstrip(".")


def _rate(value: Optional[float]) -> str:
    return "" if value is None else f"{value:.4f}"


def _group_columns(by: str) -> List[str]:
    if by == "campaign":
        return ["campaign"]
    if by == "ad_group":
        return ["campaign", "ad_group"]
    return []


def _group_values(group: GroupAnalysis) -> List[str]:
    if group.by == "campaign":
        return [group.campaign]
    if group.by == "ad_group":
        return [group.campaign, group.ad_group]
    return []


def _metric_cells(m: Metrics) -> List[str]:
    return [
        _num(m.impressions),
        _num(m.clicks),
        _num(m.cost),
        _num(m.conversions),
        _num(m.conv_value),
        _rate(m.ctr),
        _num(m.cpc, 4),
        _rate(m.cvr),
        _num(m.cpa),
        _num(m.roas, 4),
    ]


_METRIC_HEADER = [
    "impressions", "clicks", "cost", "conversions", "conv_value",
    "ctr", "cpc", "cvr", "cpa", "roas",
]


def write_ngrams_csv(groups: Sequence[GroupAnalysis], path: Path) -> int:
    """Every phrase with its metrics. Returns the number of rows written."""
    by = groups[0].by if groups else "account"
    rows = 0
    with open(path, "w", newline="", encoding=_ENCODING) as handle:
        writer = csv.writer(handle)
        writer.writerow(_group_columns(by) + ["phrase", "size", "terms"] + _METRIC_HEADER)
        for group in groups:
            prefix = _group_values(group)
            for phrase in group.phrases:
                writer.writerow(
                    prefix
                    + [phrase.text, phrase.size, phrase.terms]
                    + _metric_cells(phrase.metrics)
                )
                rows += 1
    return rows


def write_negatives_csv(results: Sequence[NegativeResult], path: Path) -> int:
    """All flagged phrases (negative, review, covered) with the evidence."""
    by = results[0].group.by if results else "account"
    rows = 0
    with open(path, "w", newline="", encoding=_ENCODING) as handle:
        writer = csv.writer(handle)
        writer.writerow(
            _group_columns(by)
            + [
                "phrase", "status", "terms", "impressions", "clicks", "cost", "conversions",
                "cvr", "baseline_cvr", "expected_conversions", "p_value", "q_value",
                "click_share", "covered_by", "reasons",
            ]
        )
        for result in results:
            prefix = _group_values(result.group)
            for cand in result.candidates:
                m = cand.phrase.metrics
                writer.writerow(
                    prefix
                    + [
                        cand.phrase.text,
                        cand.status,
                        cand.phrase.terms,
                        _num(m.impressions),
                        _num(m.clicks),
                        _num(m.cost),
                        _num(m.conversions),
                        _rate(m.cvr),
                        _rate(cand.baseline_cvr),
                        _num(cand.expected_conversions),
                        "" if cand.p_value is None else f"{cand.p_value:.3g}",
                        "" if cand.q_value is None else f"{cand.q_value:.3g}",
                        _rate(cand.click_share),
                        cand.covered_by or "",
                        "; ".join(cand.reasons),
                    ]
                )
                rows += 1
    return rows


_EDITOR_TYPES = {
    ("campaign", "phrase"): "Campaign Negative Phrase",
    ("campaign", "broad"): "Campaign Negative Broad",
    ("ad_group", "phrase"): "Negative Phrase",
    ("ad_group", "broad"): "Negative Broad",
}


def write_editor_csv(results: Sequence[NegativeResult], path: Path, match: str = "phrase") -> int:
    """Google Ads Editor import file (Account > Import > From file).

    Only for campaign or ad group grouping, because Editor needs to know
    where each negative goes.
    """
    rows = 0
    with open(path, "w", newline="", encoding=_ENCODING) as handle:
        writer = csv.writer(handle)
        writer.writerow(["Campaign", "Ad group", "Keyword", "Criterion Type"])
        for result in results:
            group = result.group
            if group.by == "account":
                raise ValueError("Google Ads Editor files need campaign or ad group grouping")
            criterion = _EDITOR_TYPES[(group.by, match)]
            for cand in result.negatives:
                ad_group = group.ad_group if group.by == "ad_group" else ""
                writer.writerow([group.campaign, ad_group, cand.phrase.text, criterion])
                rows += 1
    return rows


def write_keyword_list(results: Sequence[NegativeResult], path: Path, match: str = "phrase") -> int:
    """One keyword per line, ready to paste into a negative keyword list."""
    seen = set()
    lines: List[str] = []
    for result in results:
        for cand in result.negatives:
            if cand.phrase.text not in seen:
                seen.add(cand.phrase.text)
                lines.append(format_keyword(cand.phrase.text, match))
    Path(path).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return len(lines)


# ---------------------------------------------------------------------------
# Markdown summary


def _money(value: Optional[float]) -> str:
    return "\u2014" if value is None else f"{value:,.2f}"


def _count(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def _pct(value: Optional[float]) -> str:
    return "\u2014" if value is None else f"{value:.2%}"


def _ratio(value: Optional[float]) -> str:
    return "\u2014" if value is None else f"{value:,.2f}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> List[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines.extend("| " + " | ".join(_cell(c) for c in row) + " |" for row in rows)
    return lines


def _totals_line(m: Metrics, terms: int) -> str:
    return (
        f"{terms:,} search terms \u00b7 {_count(m.impressions)} impr. \u00b7 "
        f"{_count(m.clicks)} clicks \u00b7 cost {_money(m.cost)} \u00b7 "
        f"{_count(m.conversions)} conv. \u00b7 CTR {_pct(m.ctr)} \u00b7 CVR {_pct(m.cvr)} \u00b7 "
        f"CPA {_money(m.cpa)} \u00b7 ROAS {_ratio(m.roas)}"
    )


def _impact_line(result: NegativeResult, match: str = "phrase") -> str:
    totals = result.group.totals
    blocked = result.blocked
    share = blocked.cost / totals.cost if totals.cost else 0.0
    lead = (
        "Added as phrase-match negatives, these would have blocked "
        if match == "phrase"
        else "Added as broad-match negatives, these would have blocked at least "
    )
    return (
        lead + f"**{result.blocked_terms:,} search terms, {_count(blocked.clicks)} clicks and "
        f"{_money(blocked.cost)} of cost ({share:.1%} of spend)**, "
        f"giving up {blocked.conversions:g} conversions."
    )


def _is_ngram(phrase: Phrase) -> bool:
    return phrase.terms >= 2 and not (phrase.size == 1 and phrase.texts[0] in STOPWORDS)


def _candidate_rows(cands: Sequence[Candidate]) -> List[List[str]]:
    rows = []
    for cand in cands:
        m = cand.phrase.metrics
        rows.append(
            [
                cand.phrase.text,
                f"{cand.phrase.terms:,}",
                _count(m.clicks),
                _money(m.cost),
                f"{m.conversions:g}",
                f"{cand.expected_conversions:.1f}",
                "; ".join(cand.reasons),
            ]
        )
    return rows


def render_summary(
    results: Sequence[NegativeResult],
    *,
    sources: Sequence[str] = (),
    currency: str = "",
    segmenter: str = "char",
    sizes: Sequence[int] = (1, 2, 3),
    top: int = 20,
    generated: Optional[date] = None,
    version: str = "",
    match: str = "phrase",
) -> str:
    """Markdown report of the analysis."""
    generated = generated or date.today()
    by = results[0].group.by if results else "account"
    cost_label = f"Cost ({currency})" if currency else "Cost"
    first = results[0].settings if results else None
    lines: List[str] = ["# negmine report", ""]
    meta = [
        f"Generated {generated.isoformat()}" + (f" by negmine {version}" if version else ""),
        "Input: " + (", ".join(Path(s).name for s in sources) if sources else "\u2014"),
        f"Grouping: {by.replace('_', ' ')}",
        f"Segmenter: {segmenter}",
        "N-gram sizes: " + ", ".join(str(s) for s in sizes),
    ]
    lines.append(" \u00b7 ".join(meta))
    if first is not None:
        rule = (
            f"p \u2264 {first.alpha:g} per phrase" if first.alpha is not None
            else f"false discovery rate \u2264 {first.fdr:g}" if first.fdr is not None
            else "statistical test off"
        )
        extra = (
            f"; or no conversions after {first.cpa_multiple:g}\u00d7 "
            f"target CPA {first.target_cpa:,.2f}"
            if first.target_cpa else ""
        )
        lines += [
            "",
            f"Flagging rule: at least {first.min_clicks:g} clicks, conversion rate below the "
            f"group's baseline at {rule}{extra}.",
        ]

    if len(results) > 1:
        lines += ["", "## Overview", ""]
        lines += _table(
            ["Group", "Terms", "Clicks", cost_label, "Conv.", "CVR", "Negatives", "Review",
             "Blocked cost"],
            [
                [
                    r.group.label,
                    f"{len(r.group.terms):,}",
                    _count(r.group.totals.clicks),
                    _money(r.group.totals.cost),
                    _count(r.group.totals.conversions),
                    _pct(r.group.totals.cvr),
                    str(len(r.negatives)),
                    str(len(r.review)),
                    _money(r.blocked.cost),
                ]
                for r in results
            ],
        )

    for result in results:
        group = result.group
        lines += ["", f"## {group.label}", "", _totals_line(group.totals, len(group.terms))]
        if not group.totals.conversions:
            lines += [
                "",
                "> No conversions in this group, so the statistical test cannot run. "
                "Use --target-cpa to flag phrases that spent without converting.",
            ]

        negatives = result.negatives
        lines += ["", f"### Negative keyword candidates ({len(negatives)})", ""]
        if negatives:
            lines += [_impact_line(result, match), ""]
            lines += _table(
                ["Phrase", "Terms", "Clicks", cost_label, "Conv.", "Expected", "Why"],
                _candidate_rows(negatives[:top]),
            )
            if len(negatives) > top:
                lines += ["", f"\u2026and {len(negatives) - top} more in negatives.csv."]
        else:
            lines.append(f"None. {result.tested} phrases had enough data to test.")

        review = result.review
        if review:
            lines += ["", f"### Needs review ({len(review)})", ""]
            lines += _table(
                ["Phrase", "Terms", "Clicks", cost_label, "Conv.", "Expected", "Why"],
                _candidate_rows(review[:top]),
            )
            if len(review) > top:
                lines += ["", f"\u2026and {len(review) - top} more in negatives.csv."]

        shared = [p for p in group.phrases if _is_ngram(p)]
        lines += ["", "### Top n-grams by cost (found in 2+ search terms)", ""]
        lines += _table(
            ["Phrase", "Terms", "Clicks", cost_label, "Conv.", "CVR", "CPA", "ROAS"],
            [
                [
                    p.text,
                    f"{p.terms:,}",
                    _count(p.metrics.clicks),
                    _money(p.metrics.cost),
                    f"{p.metrics.conversions:g}",
                    _pct(p.metrics.cvr),
                    _money(p.metrics.cpa),
                    _ratio(p.metrics.roas),
                ]
                for p in shared[:top]
            ],
        )
    lines.append("")
    return "\n".join(lines)
