"""Read Google Ads search terms reports.

Handles the files people actually have on disk:

* the Google Ads web UI download (".csv", UTF-8, with a title row, a date-range
  row and ``Total:`` rows at the bottom);
* the "Excel .csv" download (UTF-16, tab separated);
* the same files re-saved by a spreadsheet app (often Big5, GB18030, Shift-JIS
  or EUC-KR on East Asian systems; the encoding is chosen from the localized
  headers and the text itself, ``encoding=`` overrides it);
* Google Ads API / GAQL exports (``search_term_view.search_term``,
  ``metrics.cost_micros`` ...);
* localized column headers (English, Traditional and Simplified Chinese,
  Japanese, Korean). Anything else can be mapped with ``columns=``.
"""

from __future__ import annotations

import codecs
import csv
import io
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

__all__ = [
    "FIELDS",
    "Report",
    "ReportError",
    "SearchTermRow",
    "header_key",
    "load_report",
    "load_reports",
    "parse_number",
]

PathLike = Union[str, Path]


class ReportError(ValueError):
    """The file cannot be read as a search terms report."""


@dataclass
class SearchTermRow:
    """One row of a search terms report."""

    term: str
    impressions: float = 0.0
    clicks: float = 0.0
    cost: float = 0.0
    conversions: float = 0.0
    conv_value: float = 0.0
    campaign: str = ""
    ad_group: str = ""
    match_type: str = ""


@dataclass
class Report:
    """Rows read from one or more files, plus what was learned while reading."""

    rows: List[SearchTermRow]
    sources: List[str]
    #: field name -> header text found in the (first) file
    columns: Dict[str, str]
    encoding: str = ""
    delimiter: str = ","
    currency: str = ""
    skipped_total_rows: int = 0
    skipped_excluded: int = 0
    warnings: List[str] = field(default_factory=list)


def header_key(text: str) -> str:
    """Comparable form of a column header: NFKC, casefolded, letters/digits only."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in text if ch.isalnum())


_ALIASES: Dict[str, Tuple[str, ...]] = {
    "term": (
        "Search term", "Search terms", "Search query", "Query",
        "search_term_view.search_term",
        "搜尋字詞", "搜索字词", "搜索词", "検索語句", "検索語", "검색어",
    ),
    "impressions": (
        "Impr.", "Impressions", "metrics.impressions",
        "曝光", "曝光次數", "展示次數", "展示次数", "表示回数", "노출수",
    ),
    "clicks": (
        "Clicks", "metrics.clicks",
        "點擊", "點擊次數", "点击次数", "クリック数", "클릭수",
    ),
    "cost": (
        "Cost", "Spend", "metrics.cost",
        "費用", "费用", "花費", "비용",
    ),
    "cost_micros": ("Cost micros", "metrics.cost_micros"),
    "conversions": (
        "Conversions", "Conv.", "metrics.conversions",
        "轉換", "轉換次數", "转化", "转化次数",
        "コンバージョン", "コンバージョン数", "전환수",
    ),
    "conv_value": (
        "Conv. value", "Conversion value", "Conversions value", "metrics.conversions_value",
        "轉換價值", "转化价值", "コンバージョン値", "コンバージョンの値", "전환 가치",
    ),
    "campaign": (
        "Campaign", "Campaign name", "campaign.name",
        "廣告活動", "广告系列", "キャンペーン", "캠페인",
    ),
    "ad_group": (
        "Ad group", "Ad group name", "ad_group.name",
        "廣告群組", "广告组", "広告グループ", "광고그룹",
    ),
    "match_type": (
        "Match type", "Search term match type", "segments.search_term_match_type",
        "比對類型", "匹配类型", "マッチタイプ", "검색어 일치유형",
    ),
    "status": (
        "Added/Excluded", "Status", "search_term_view.status",
        "已新增/已排除", "已添加/已排除", "追加済み/除外済み", "추가됨/제외됨",
    ),
    "currency": (
        "Currency code", "Currency", "customer.currency_code",
        "貨幣代碼", "货币代码", "通貨コード", "통화 코드",
    ),
}

#: Fields that can be mapped to a column (``columns=`` / ``--column``).
FIELDS: Tuple[str, ...] = tuple(_ALIASES)

_ALIAS_KEYS: Dict[str, frozenset] = {
    name: frozenset(header_key(alias) for alias in aliases) for name, aliases in _ALIASES.items()
}

_ALL_ALIAS_KEYS: frozenset = frozenset().union(*_ALIAS_KEYS.values())

_TOTAL_RE = re.compile(r"^\s*(?:total|總計|总计|合計|合计|합계)\s*[:：]", re.IGNORECASE)
_PLACEHOLDER_TERMS = frozenset(
    header_key(t)
    for t in ("Other search terms", "其他搜尋字詞", "其他搜索字词", "その他の検索語句")
)
_EXCLUDED_MARKERS = ("exclu", "排除", "除外", "제외")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def parse_number(value: Optional[str], decimal_comma: bool = False) -> float:
    """Parse a report cell such as ``1,234.56``, ``US$1,234``, ``12.5%`` or ``--``.

    Empty cells and dashes are 0. With ``decimal_comma=True``, ``1.234,56`` is
    read as 1234.56.
    """
    text = unicodedata.normalize("NFKC", value or "").strip()
    if not text or not text.strip("-–— "):
        return 0.0
    negative = text.startswith("(") and text.endswith(")")
    for space in (" ", " ", " "):
        text = text.replace(space, "")
    if decimal_comma:
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")
    match = _NUMBER_RE.search(text)
    if not match:
        return 0.0
    number = float(match.group())
    return -abs(number) if negative else number


_LEGACY_ENCODINGS = ("cp950", "gb18030", "cp932", "cp949")


def _decode_candidates(data: bytes, encoding: Optional[str]) -> List[Tuple[str, str]]:
    """Possible decodings of the file, most likely first."""
    if encoding:
        try:
            return [(data.decode(encoding), encoding)]
        except (LookupError, UnicodeDecodeError) as exc:
            raise ReportError(f"cannot decode the file as {encoding}: {exc}") from exc
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return [(data.decode("utf-16"), "utf-16")]
    if data.startswith(codecs.BOM_UTF8):
        return [(data[len(codecs.BOM_UTF8):].decode("utf-8", errors="replace"), "utf-8-sig")]
    head = data[:400]
    if head and head.count(b"\x00") > len(head) // 4:
        guess = "utf-16-le" if head[1:2] == b"\x00" else "utf-16-be"
        return [(data.decode(guess, errors="replace"), guess)]
    try:
        return [(data.decode("utf-8"), "utf-8")]
    except UnicodeDecodeError:
        pass
    candidates = []
    for candidate in _LEGACY_ENCODINGS:
        try:
            candidates.append((data.decode(candidate), candidate))
        except UnicodeDecodeError:
            continue
    if not candidates:
        raise ReportError("cannot detect the file encoding; pass it with --encoding")
    return candidates


def _plausibility(text: str) -> int:
    """Rough score of how much a decoding looks like real East Asian text.

    Wrong legacy decodings still succeed, but they produce half-width katakana,
    private-use and rare characters instead of kana, common Han and Hangul.
    """
    score = 0
    for ch in text[:50000]:
        code = ord(ch)
        if code < 0x80:
            continue
        if 0x3040 <= code <= 0x30FF:
            score += 2
        elif 0x4E00 <= code <= 0x9FFF or 0xAC00 <= code <= 0xD7A3:
            score += 1
        elif 0xFF61 <= code <= 0xFF9F:
            score -= 3
        elif 0xE000 <= code <= 0xF8FF or code == 0xFFFD:
            score -= 5
        else:
            score -= 1
    return score


def _find_header(rows: Sequence[Sequence[str]], term_keys: Iterable[str]) -> Optional[int]:
    keys = frozenset(term_keys)
    for index, row in enumerate(rows[:40]):
        # A title row ("Search terms") can look like a header; a header has columns.
        if len(row) >= 2 and any(header_key(cell) in keys for cell in row):
            return index
    return None


def _split_rows(text: str, term_keys: frozenset) -> Tuple[List[List[str]], int, str]:
    sample = "\n".join(text.splitlines()[:60])
    delimiters = sorted(["\t", ",", ";"], key=lambda d: -sample.count(d))
    for delimiter in delimiters:
        head = list(csv.reader(io.StringIO(sample), delimiter=delimiter))
        index = _find_header(head, term_keys)
        if index is not None:
            rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
            return rows, index, delimiter
    first = text.splitlines()[0][:120] if text.strip() else "(empty file)"
    raise ReportError(
        "no search term column found. Expected a header such as 'Search term' "
        f"(first line of the file: {first!r}). Map it with --column term=\"<header>\"."
    )


def _map_columns(header: Sequence[str], overrides: Mapping[str, str]) -> Dict[str, int]:
    keys = [header_key(cell) for cell in header]
    mapping: Dict[str, int] = {}
    for name, wanted in overrides.items():
        if name not in _ALIASES:
            raise ReportError(f"unknown field {name!r}; fields are: {', '.join(FIELDS)}")
        wanted_key = header_key(wanted)
        if wanted_key not in keys:
            raise ReportError(
                f"column {wanted!r} (for {name}) not found; the header row is: "
                + ", ".join(repr(c) for c in header)
            )
        mapping[name] = keys.index(wanted_key)
    used = set(mapping.values())
    for index, key in enumerate(keys):
        if index in used:
            continue
        for name, aliases in _ALIAS_KEYS.items():
            if name not in mapping and key in aliases:
                mapping[name] = index
                used.add(index)
                break
    return mapping


def load_report(
    path: PathLike,
    *,
    encoding: Optional[str] = None,
    columns: Optional[Mapping[str, str]] = None,
    decimal_comma: bool = False,
    include_excluded: bool = False,
) -> Report:
    """Read one search terms report.

    ``columns`` maps field names (see :data:`FIELDS`) to header texts for
    reports whose headers are not recognized automatically.
    Rows whose search term is already excluded (``Added/Excluded`` says
    *Excluded*) are skipped unless ``include_excluded`` is true.
    """
    source = Path(path)
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise ReportError(f"{source}: {exc.strerror or exc}") from exc
    overrides = dict(columns or {})
    term_keys = _ALIAS_KEYS["term"]
    if "term" in overrides:
        term_keys = term_keys | {header_key(overrides["term"])}
    candidates = _decode_candidates(data, encoding)
    if len(candidates) == 1:
        used_encoding = candidates[0][1]
        rows, header_index, delimiter = _split_rows(candidates[0][0], term_keys)
    else:
        best = None
        for text, name in candidates:
            try:
                parsed = _split_rows(text, term_keys)
            except ReportError:
                continue
            header_cells = parsed[0][parsed[1]]
            localized = any(
                not cell.isascii() and header_key(cell) in _ALL_ALIAS_KEYS for cell in header_cells
            )
            score = (localized, _plausibility(text))
            if best is None or score > best[0]:
                best = (score, name, parsed)
        if best is None:
            raise ReportError(
                "the file is not UTF-8 and no search term column was found in any common "
                "encoding; pass --encoding (e.g. cp950, gb18030, cp932, cp949) and, if the "
                "header is not recognized, --column term=\"<header>\""
            )
        _, used_encoding, (rows, header_index, delimiter) = best
    header = rows[header_index]
    mapping = _map_columns(header, overrides)

    warnings: List[str] = []
    if "clicks" not in mapping:
        raise ReportError(
            "no clicks column found; the header row is: "
            + ", ".join(repr(c) for c in header)
            + '. Map it with --column clicks="<header>".'
        )
    if "cost" not in mapping and "cost_micros" not in mapping:
        warnings.append(f"{source.name}: no cost column; cost, CPA and ROAS will be 0")
    if "conversions" not in mapping:
        warnings.append(
            f"{source.name}: no conversions column; only cost-based rules can flag negatives"
        )

    def cell(row: Sequence[str], name: str) -> str:
        index = mapping.get(name)
        if index is None or index >= len(row):
            return ""
        return row[index].strip()

    def number(row: Sequence[str], name: str) -> float:
        return parse_number(cell(row, name), decimal_comma)

    result: List[SearchTermRow] = []
    currencies: Counter = Counter()
    totals = excluded = 0
    for row in rows[header_index + 1:]:
        if not any(c.strip() for c in row):
            continue
        term = cell(row, "term")
        if _TOTAL_RE.match(row[0]) or _TOTAL_RE.match(term):
            totals += 1
            continue
        if not term or term.strip("-–— ") == "" or header_key(term) in _PLACEHOLDER_TERMS:
            totals += 1
            continue
        status = header_key(cell(row, "status"))
        if not include_excluded and any(marker in status for marker in _EXCLUDED_MARKERS):
            excluded += 1
            continue
        if "cost" in mapping:
            cost = number(row, "cost")
        else:
            cost = number(row, "cost_micros") / 1_000_000
        currency = cell(row, "currency")
        if currency and currency.strip("-–— "):
            currencies[currency] += 1
        result.append(
            SearchTermRow(
                term=term,
                impressions=number(row, "impressions"),
                clicks=number(row, "clicks"),
                cost=cost,
                conversions=number(row, "conversions"),
                conv_value=number(row, "conv_value"),
                campaign=cell(row, "campaign"),
                ad_group=cell(row, "ad_group"),
                match_type=cell(row, "match_type"),
            )
        )

    if not result:
        warnings.append(f"{source.name}: the report has a header but no search term rows")
    return Report(
        rows=result,
        sources=[str(source)],
        columns={name: header[index] for name, index in mapping.items()},
        encoding=used_encoding,
        delimiter=delimiter,
        currency=currencies.most_common(1)[0][0] if currencies else "",
        skipped_total_rows=totals,
        skipped_excluded=excluded,
        warnings=warnings,
    )


def load_reports(paths: Sequence[PathLike], **options) -> Report:
    """Read several reports (e.g. one per account or per month) as one."""
    if not paths:
        raise ReportError("no input files")
    reports = [load_report(p, **options) for p in paths]
    first = reports[0]
    merged = Report(
        rows=[row for r in reports for row in r.rows],
        sources=[s for r in reports for s in r.sources],
        columns=first.columns,
        encoding=first.encoding,
        delimiter=first.delimiter,
        currency=next((r.currency for r in reports if r.currency), ""),
        skipped_total_rows=sum(r.skipped_total_rows for r in reports),
        skipped_excluded=sum(r.skipped_excluded for r in reports),
        warnings=[w for r in reports for w in r.warnings],
    )
    currencies = {r.currency for r in reports if r.currency}
    if len(currencies) > 1:
        merged.warnings.append(
            "the files use different currencies (" + ", ".join(sorted(currencies)) + "); "
            "costs are added as-is"
        )
    return merged
