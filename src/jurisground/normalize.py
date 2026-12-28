from __future__ import annotations

import re
import unicodedata

from .numbers import _canonical_number, _iter_number_matches

_GENERIC_STOPWORDS = {
    "and", "the", "that", "this", "with", "from", "into", "than", "then", "for", "are", "was",
    "were", "has", "have", "had", "not", "but", "or", "of", "to", "in", "on", "a", "an", "is",
    "oraz", "który", "która", "które", "tego", "tej", "tych", "jest", "był", "była", "było",
    "został", "została", "zostało", "przez", "dla", "jako", "jego", "jej", "wobec", "zgodnie",
    "przy", "albo", "jednak",
}

_SUPERSCRIPT_SUBSCRIPT_RE = re.compile(
    r"([\u00b2\u00b3\u00b9\u2070\u2074-\u2079\u2080-\u2089]+)"
)
_SEGMENT_TOKEN_RE = re.compile(
    r"[\w-]+(?:[.,/:][\w-]+)*",
    flags=re.UNICODE,
)


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("\u00ad", "").replace("\u00a0", " ").replace("\u202f", " ").replace("\u2212", "-")
    return re.sub(r"\s+", " ", value.casefold()).strip()


def _normalize_for_tokens(value: str) -> str:
    text = value or ""
    if _SUPERSCRIPT_SUBSCRIPT_RE.search(text):
        chunks = _SUPERSCRIPT_SUBSCRIPT_RE.split(text)
        text = "".join(
            chunk if idx % 2 else unicodedata.normalize("NFKC", chunk)
            for idx, chunk in enumerate(chunks)
        )
    else:
        text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u00ad", "").replace("\u00a0", " ").replace("\u202f", " ").replace("\u2212", "-")
    return re.sub(r"\s+", " ", text.casefold()).strip()


def token_text(value: str) -> str:
    value = normalize_text(value)
    chars = []
    for ch in value:
        chars.append(ch if (ch.isalnum() or ch in "_-") else " ")
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def _emit_word_token(raw_token: str, out: list[str]) -> None:
    token = raw_token.strip("-_") if any(ch.isalpha() for ch in raw_token) else raw_token
    if not token or token in _GENERIC_STOPWORDS or not any(ch.isalnum() for ch in token):
        return
    if token.isdigit() or len(token) >= 3:
        out.append(token)


def _text_segment_tokens(segment: str, out: list[str]) -> None:
    if not segment:
        return
    for match in _SEGMENT_TOKEN_RE.finditer(segment):
        piece = match.group(0)
        if any(ch.isdigit() for ch in piece):
            _emit_word_token(piece, out)
            continue
        for sub in re.split(r"[.,/:]+", piece):
            if sub:
                _emit_word_token(sub, out)


def content_tokens(value: str) -> list[str]:
    normalized = _normalize_for_tokens(value)
    if not normalized:
        return []
    out: list[str] = []
    cursor = 0
    for start, end, sign, body in _iter_number_matches(normalized):
        if start > cursor:
            _text_segment_tokens(normalized[cursor:start], out)
        out.append(_canonical_number(sign, body))
        cursor = end
    if cursor < len(normalized):
        _text_segment_tokens(normalized[cursor:], out)
    return out


def content_stems(value: str) -> list[str]:
    out = []
    for token in content_tokens(value):
        has_digit = any(char.isdigit() for char in token)
        out.append(token if has_digit else (token[:5] if len(token) >= 5 else token))
    return out
