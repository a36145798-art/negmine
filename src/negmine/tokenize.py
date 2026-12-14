"""Tokenization of search terms, with support for scripts written without spaces.

Latin, Cyrillic, Hangul, Devanagari and other space-delimited scripts are split
into words (letters, digits and combining marks). Thai, Lao, Khmer and Burmese
are written without spaces and are not segmented: each space-separated chunk
is one word.
Han characters and Japanese kana have no spaces between words, so they go
through a *segmenter*:

``char``  (default)
    Every Han/kana character is one token. N-grams of 2+ characters are
    built inside each unbroken run, so ``冷氣清洗`` yields ``冷氣``, ``氣清``,
    ``清洗``, ``冷氣清`` ... No dictionary and no dependencies are needed;
    phrase consolidation (see :mod:`negmine.analysis`) later merges the
    fragments back into the longest phrase the evidence supports.
``jieba``
    Chinese word segmentation with the optional ``jieba`` package.
``run``
    Each unbroken run of Han/kana characters is a single token. Use this when
    your search terms already put spaces between words.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, Iterator, List, Sequence, Tuple

__all__ = [
    "SEGMENTERS",
    "Token",
    "find_sequence",
    "is_valid_span",
    "iter_spans",
    "join_span",
    "normalize",
    "tokenize",
]

# Characters of scripts that are written without spaces between words and are
# segmented here: Han and Japanese kana.
_CJ_RE = re.compile(
    "["
    "々"  # ideographic iteration mark
    "぀-ゟ"  # Hiragana
    "゠-ヺー-ヿ"  # Katakana (without the middle dot)
    "ㇰ-ㇿ"  # Katakana phonetic extensions
    "㐀-䶿"  # CJK Unified Ideographs Extension A
    "一-鿿"  # CJK Unified Ideographs
    "豈-﫿"  # CJK Compatibility Ideographs
    "\U00020000-\U0003134f"  # CJK Extensions B-G
    "]"
)
# Characters allowed inside a word when a letter or digit follows them.
_JOINERS = frozenset("'.&-")


def _kind(ch: str) -> str:
    """'cj' for Han/kana, 'word' for letters, digits and combining marks, else 'sep'."""
    if _CJ_RE.match(ch):
        return "cj"
    if unicodedata.category(ch)[0] in "LNM":
        return "word"
    return "sep"


def _scan(text: str) -> Iterator[Tuple[str, str, int, int]]:
    """Yield ``(kind, text, start, end)`` for each word or Han/kana run."""
    kinds = [_kind(ch) for ch in text]
    size = len(text)
    i = 0
    while i < size:
        kind = kinds[i]
        if kind == "sep":
            i += 1
            continue
        j = i + 1
        if kind == "cj":
            while j < size and kinds[j] == "cj":
                j += 1
        else:
            while j < size:
                if kinds[j] == "word":
                    j += 1
                elif text[j] in _JOINERS and j + 1 < size and kinds[j + 1] == "word":
                    j += 2
                else:
                    break
        yield kind, text[i:j], i, j
        i = j


#: Shortest n-gram (in characters) built from character tokens.
MIN_CHAR_GRAM = 2


@dataclass(frozen=True)
class Token:
    """One token of a normalized search term."""

    text: str
    #: Han/kana text (from any segmenter).
    cjk: bool
    #: A single Han/kana character produced by the ``char`` segmenter.
    char: bool
    #: Directly attached to the previous token, with no space or punctuation.
    glued: bool


def normalize(text: str) -> str:
    """NFKC-normalize (full-width to half-width), unify apostrophes, casefold."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'")
    return text.casefold().strip()


def _seg_char(run: str) -> List[str]:
    return list(run)


def _seg_run(run: str) -> List[str]:
    return [run]


_jieba = None


def _seg_jieba(run: str) -> List[str]:
    global _jieba
    if _jieba is None:
        try:
            import jieba  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise ImportError(
                "the 'jieba' segmenter needs the jieba package: pip install jieba"
            ) from exc
        jieba.setLogLevel(logging.WARNING)
        _jieba = jieba
    return [w for w in _jieba.lcut(run) if w.strip()]


SEGMENTERS: Dict[str, Callable[[str], List[str]]] = {
    "char": _seg_char,
    "jieba": _seg_jieba,
    "run": _seg_run,
}


def tokenize(text: str, segmenter: str = "char") -> List[Token]:
    """Split a search term into tokens."""
    try:
        seg = SEGMENTERS[segmenter]
    except KeyError:
        raise ValueError(
            f"unknown segmenter {segmenter!r}; choose one of: {', '.join(SEGMENTERS)}"
        ) from None
    char_mode = segmenter == "char"
    tokens: List[Token] = []
    prev_end = -1
    for kind, piece_text, start, end in _scan(normalize(text)):
        glued = bool(tokens) and start == prev_end
        prev_end = end
        if kind == "word":
            tokens.append(Token(piece_text, cjk=False, char=False, glued=glued))
            continue
        for i, piece in enumerate(seg(piece_text)):
            tokens.append(Token(piece, cjk=True, char=char_mode, glued=glued if i == 0 else True))
    return tokens


def _splits_run(tokens: Sequence[Token], boundary: int) -> bool:
    """True if ``boundary`` (between tokens[boundary-1] and tokens[boundary])
    falls inside an unbroken run of characters."""
    if boundary <= 0 or boundary >= len(tokens):
        return False
    left, right = tokens[boundary - 1], tokens[boundary]
    return left.char and right.char and right.glued


def is_valid_span(tokens: Sequence[Token], start: int, end: int) -> bool:
    """Whether ``tokens[start:end]`` is a meaningful n-gram.

    * A span made only of single characters must be at least
      :data:`MIN_CHAR_GRAM` long (single Han characters are too ambiguous).
    * A character n-gram never jumps across a space (``冷氣 清洗`` does not
      yield ``氣清``).
    * A span mixing words and characters must not cut a character run in
      half (``iphone維修`` yields ``iphone維修``, never ``iphone維``).
    """
    if start < 0 or end > len(tokens) or end - start < 1:
        return False
    span = tokens[start:end]
    if not any(t.char for t in span):
        return True
    all_char = all(t.char for t in span)
    if all_char and len(span) < MIN_CHAR_GRAM:
        return False
    for i in range(start + 1, end):
        if tokens[i].char and tokens[i - 1].char and not tokens[i].glued:
            return False
    if not all_char and (_splits_run(tokens, start) or _splits_run(tokens, end)):
        return False
    return True


def iter_spans(tokens: Sequence[Token], sizes: Iterable[int]) -> Iterator[Tuple[int, int]]:
    """Yield ``(start, end)`` for every valid n-gram of the given sizes."""
    count = len(tokens)
    for size in sizes:
        for start in range(0, count - size + 1):
            end = start + size
            if is_valid_span(tokens, start, end):
                yield start, end


def join_span(tokens: Sequence[Token], start: int, end: int) -> str:
    """Display text of a span: tokens joined by a space unless they were glued."""
    parts = [tokens[start].text]
    for i in range(start + 1, end):
        if not tokens[i].glued:
            parts.append(" ")
        parts.append(tokens[i].text)
    return "".join(parts)


def find_sequence(tokens: Sequence[Token], texts: Sequence[str], glue: Sequence[bool]) -> int:
    """Index where the token sequence ``texts`` (with the given internal glue
    flags) starts in ``tokens``, or -1."""
    size = len(texts)
    first = texts[0]
    for start in range(0, len(tokens) - size + 1):
        if tokens[start].text != first:
            continue
        for j in range(1, size):
            token = tokens[start + j]
            if token.text != texts[j] or token.glued != glue[j - 1]:
                break
        else:
            return start
    return -1
