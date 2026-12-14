"""Command line interface: ``negmine REPORT.csv [REPORT.csv ...] [options]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import __version__
from .analysis import analyze
from .export import (
    MATCH_TYPES,
    render_summary,
    write_editor_csv,
    write_keyword_list,
    write_negatives_csv,
    write_ngrams_csv,
)
from .negatives import NegativeSettings, find_negatives
from .report import FIELDS, ReportError, load_reports
from .tokenize import SEGMENTERS


def parse_sizes(text: str) -> List[int]:
    """``"1-3"`` -> [1, 2, 3]; ``"1,2,4"`` -> [1, 2, 4]."""
    sizes = set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            low, _, high = part.partition("-")
            sizes.update(range(int(low), int(high) + 1))
        else:
            sizes.add(int(part))
    if not sizes or min(sizes) < 1 or max(sizes) > 8:
        raise ValueError("sizes must be between 1 and 8")
    return sorted(sizes)


def _sizes_arg(text: str) -> List[int]:
    try:
        return parse_sizes(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid sizes {text!r}: {exc}") from None


def _column_arg(text: str) -> tuple:
    name, sep, header = text.partition("=")
    name = name.strip().replace("-", "_")
    if not sep or not name or not header.strip():
        raise argparse.ArgumentTypeError(f"expected FIELD=HEADER, got {text!r}")
    if name not in FIELDS:
        raise argparse.ArgumentTypeError(f"unknown field {name!r}; fields: {', '.join(FIELDS)}")
    return name, header.strip()


def _fraction_arg(text: str) -> float:
    value = float(text)
    if not 0 < value < 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="negmine",
        description=(
            "N-gram analysis and negative keyword mining for Google Ads search terms "
            "reports. Works with Chinese and Japanese search terms."
        ),
        epilog="Example: negmine search_terms.csv --by campaign --target-cpa 50 --protect acme",
    )
    parser.add_argument("reports", nargs="+", type=Path, metavar="REPORT",
                        help="search terms report(s) downloaded from Google Ads (CSV or Excel CSV)")
    parser.add_argument("-o", "--out", type=Path, default=Path("negmine-out"),
                        help="output folder (default: %(default)s)")
    parser.add_argument("--by", choices=["account", "campaign", "ad-group"], default="account",
                        help="analyze the whole account, or each campaign / ad group separately "
                             "(default: %(default)s)")
    parser.add_argument("--sizes", type=_sizes_arg, default=[1, 2, 3], metavar="N[-M]",
                        help="n-gram sizes in words (characters for Chinese/Japanese), e.g. 1-3 "
                             "(default: 1-3)")
    parser.add_argument("--segmenter", choices=sorted(SEGMENTERS), default="char",
                        help="how to split Chinese/Japanese text: char (default), jieba "
                             "(needs: pip install jieba), run")
    parser.add_argument("--raw", action="store_true",
                        help="keep raw n-grams instead of consolidating them into phrases")

    rules = parser.add_argument_group("flagging rules")
    rules.add_argument("--min-clicks", type=float, default=10, metavar="N",
                       help="ignore phrases with fewer clicks (default: %(default)g)")
    rules.add_argument("--min-terms", type=int, default=1, metavar="N",
                       help="ignore phrases found in fewer search terms (default: %(default)d)")
    stat = rules.add_mutually_exclusive_group()
    stat.add_argument("--fdr", type=_fraction_arg, default=0.10, metavar="Q",
                      help="false discovery rate for the conversion-rate test "
                           "(default: %(default)g)")
    stat.add_argument("--alpha", type=_fraction_arg, metavar="P",
                      help="use a plain per-phrase p-value threshold instead of --fdr")
    rules.add_argument("--target-cpa", type=float, metavar="AMOUNT",
                       help="also flag phrases that spent --cpa-multiple x this without converting")
    rules.add_argument("--cpa-multiple", type=float, default=2.0, metavar="X",
                       help="multiple of --target-cpa for that rule (default: %(default)g)")
    rules.add_argument("--max-share", type=_fraction_arg, default=0.20, metavar="F",
                       help="phrases with more than this share of clicks go to review "
                            "(default: %(default)g)")
    rules.add_argument("--protect", action="append", default=[], metavar="TERM",
                       help="never suggest a negative that overlaps TERM (repeatable; "
                            "comma-separated values allowed), e.g. your brand")
    rules.add_argument("--protect-file", type=Path, metavar="FILE",
                       help="file with one protected term per line")

    out = parser.add_argument_group("output")
    out.add_argument("--match", choices=MATCH_TYPES, default="phrase",
                     help="match type of the suggested negatives (default: %(default)s)")
    out.add_argument("--top", type=int, default=20, metavar="N",
                     help="rows per table in summary.md (default: %(default)d)")
    out.add_argument("-q", "--quiet", action="store_true", help="print nothing on success")

    read = parser.add_argument_group("reading the report")
    read.add_argument("--encoding",
                      help="file encoding, if detection guesses wrong "
                           "(e.g. utf-8, cp950, gb18030, cp932, cp949)")
    read.add_argument("--decimal-comma", action="store_true",
                      help="numbers use a decimal comma (1.234,56)")
    read.add_argument("--column", type=_column_arg, action="append", default=[],
                      metavar="FIELD=HEADER",
                      help="map a column the tool does not recognize, e.g. "
                           "--column term=\"Suchbegriff\" (fields: " + ", ".join(FIELDS) + ")")
    read.add_argument("--include-excluded", action="store_true",
                      help="keep search terms that are already excluded")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _protect_terms(values: Sequence[str], file: Optional[Path]) -> List[str]:
    terms = [t.strip() for value in values for t in value.split(",") if t.strip()]
    if file is not None:
        try:
            content = file.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise ReportError(f"{file}: {exc.strerror or exc}") from exc
        terms += [line.strip() for line in content.splitlines() if line.strip()]
    return terms


def _safe_streams() -> None:
    # Search terms and campaign names can be in any script; a console or pipe
    # with a legacy encoding (cp1252 on Windows) must not crash the run.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError):  # pragma: no cover - exotic streams
                pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    _safe_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    by = args.by.replace("-", "_")
    columns: Dict[str, str] = dict(args.column)

    try:
        report = load_reports(
            args.reports,
            encoding=args.encoding,
            columns=columns,
            decimal_comma=args.decimal_comma,
            include_excluded=args.include_excluded,
        )
        protect = _protect_terms(args.protect, args.protect_file)
        groups = analyze(
            report.rows, sizes=args.sizes, segmenter=args.segmenter, by=by, consolidate=not args.raw
        )
    except (ReportError, ValueError, ImportError) as exc:
        print(f"negmine: error: {exc}", file=sys.stderr)
        return 2

    for warning in report.warnings:
        print(f"negmine: warning: {warning}", file=sys.stderr)

    settings = NegativeSettings(
        min_clicks=args.min_clicks,
        min_terms=args.min_terms,
        fdr=None if args.alpha is not None else args.fdr,
        alpha=args.alpha,
        target_cpa=args.target_cpa,
        cpa_multiple=args.cpa_multiple,
        max_share=args.max_share,
        protect=protect,
    )
    prior: Dict[str, float] = {}
    if by != "account":
        # Break ties inside a group with evidence from the whole report.
        (account,) = analyze(
            report.rows, sizes=args.sizes, segmenter=args.segmenter, consolidate=not args.raw
        )
        base = account.totals.cvr or 0.0
        prior = {
            p.text: p.metrics.clicks * base - p.metrics.conversions for p in account.phrases
        }
    results = [find_negatives(group, settings, prior) for group in groups]

    out: Path = args.out
    try:
        out.mkdir(parents=True, exist_ok=True)
        written = [out / "summary.md", out / "ngrams.csv", out / "negatives.csv"]
        (out / "summary.md").write_text(
            render_summary(
                results,
                sources=report.sources,
                currency=report.currency,
                segmenter=args.segmenter,
                sizes=args.sizes,
                top=args.top,
                version=__version__,
                match=args.match,
            ),
            encoding="utf-8",
        )
        write_ngrams_csv(groups, out / "ngrams.csv")
        write_negatives_csv(results, out / "negatives.csv")
        if by == "account":
            write_keyword_list(results, out / "negative_keywords.txt", args.match)
            written.append(out / "negative_keywords.txt")
        else:
            write_editor_csv(results, out / "google_ads_editor.csv", args.match)
            written.append(out / "google_ads_editor.csv")
    except OSError as exc:
        print(f"negmine: error: cannot write to {out}: {exc.strerror or exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        terms = sum(len(g.terms) for g in groups)
        print(
            f"negmine {__version__}: {len(report.rows):,} rows, {terms:,} search terms, "
            f"{len(groups)} group(s)"
        )
        for result in results:
            totals = result.group.totals
            share = result.blocked.cost / totals.cost if totals.cost else 0.0
            print(
                f"  {result.group.label}: {len(result.negatives)} negatives "
                f"(would block {result.blocked.cost:,.2f} = {share:.1%} of spend, "
                f"{result.blocked.conversions:g} conv.), {len(result.review)} to review"
            )
        print("Wrote " + ", ".join(str(p) for p in written))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
