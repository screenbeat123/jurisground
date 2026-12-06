from __future__ import annotations

import re
import unicodedata

from .numbers import _NUMBER_RE, _canonical_number, number_tokens

_GENERIC_STOPWORDS = {
    "and", "the", "that", "this", "with", "from", "into", "than", "then", "for", "are", "was",
    "were", "has", "have", "had", "not", "but", "or", "of", "to", "in", "on", "a", "an", "is",
    "oraz", "który", "która", "które", "tego", "tej", "tych", "jest", "był", "była", "było",
    "został", "została", "zostało", "przez", "dla", "jako", "jego", "jej", "wobec", "zgodnie",
    "należy", "może", "powinien", "powinna", "brak", "danych", "informacji", "przy", "albo", "jednak",
}


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("\u00ad", "").replace("\u00a0", " ").replace("\u202f", " ").replace("\u2212", "-")
    return re.sub(r"\s+", " ", value.casefold()).strip()


def token_text(value: str) -> str:
    value = normalize_text(value)
    chars = []
    for ch in value:
        chars.append(ch if (ch.isalnum() or ch in "_-") else " ")
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def _text_segment_tokens(segment: str, out: list[str]) -> None:
    if not segment:
        return
    chars = [ch if (ch.isalnum() or ch in "_-") else " " for ch in segment]
    for token in "".join(chars).split():
        if token in _GENERIC_STOPWORDS or not any(char.isalnum() for char in token):
            continue
        if token.isdecimal() or (token.startswith("-") and token[1:].isdecimal()):
            out.extend(number_tokens(token))
        elif token.isdigit() or len(token) >= 3:
            out.append(token)


def content_tokens(value: str) -> list[str]:
    normalized = normalize_text(value)
    if not normalized:
        return []
    out: list[str] = []
    cursor = 0
    for match in _NUMBER_RE.finditer(normalized):
        start, end = match.span()
        if start > cursor:
            _text_segment_tokens(normalized[cursor:start], out)
        out.append(_canonical_number(match.group("sign"), match.group("body")))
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
