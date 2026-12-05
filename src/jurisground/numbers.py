from __future__ import annotations

import re
import unicodedata


_PLUS_SIGNS = frozenset({"+", "\u207a", "\u208a", "\ufb29", "\ufe62", "\uff0b"})
_MINUS_SIGNS = frozenset({"-", "\u207b", "\u208b", "\u2212", "\ufe63", "\uff0d"})
_SIGN_CHARS = _PLUS_SIGNS | _MINUS_SIGNS

_PLUS_CLASS = "".join(re.escape(ch) for ch in sorted(_PLUS_SIGNS))
_MINUS_CLASS = "".join(re.escape(ch) for ch in sorted(_MINUS_SIGNS))
_SIGN_CLASS = _PLUS_CLASS + _MINUS_CLASS

_SPACE = r"[ \t\u00a0\u2007\u2008\u2009\u200a\u202f]"
_SPACE_RE = re.compile(_SPACE)
_MINUS_RE = re.compile(rf"[{_MINUS_CLASS}]")
_NUMBER_RE = re.compile(
    rf"(?<![\w{_SIGN_CLASS}])(?<!\d[.,])(?P<sign>[{_SIGN_CLASS}]?)(?P<body>"
    rf"(?:\d{{1,3}}(?:{_SPACE}\d{{3}})+(?:[.,]\d+)?"
    rf"|\d+(?:[.,]\d+)*(?:[{_MINUS_CLASS}]\d+(?:[.,]\d+)*)+"
    rf"|\d{{1,3}}(?:,\d{{3}})+\.\d+"
    rf"|\d{{1,3}}(?:\.\d{{3}})+,\d+"
    rf"|\d{{1,3}}(?:,\d{{3}}){{2,}}"
    rf"|\d{{1,3}}(?:\.\d{{3}}){{2,}}"
    rf"|\d+(?:\.\d+){{2,}}"
    rf"|\d+(?:,\d+){{2,}}"
    rf"|\d+(?:[.,]\d+)?"
    rf"))(?![\w]|[.,]\d|[{_MINUS_CLASS}]\d)"
)


def _ascii_digits(value: str) -> str:
    if value.isascii():
        return value
    return "".join(str(unicodedata.digit(ch)) if ch.isdecimal() else ch for ch in value)


def _with_sign(value: str, negative: bool) -> str:
    digits = [char for char in value if char.isdecimal()]
    nonzero = any(char != "0" for char in digits)
    return ("-" if negative and nonzero else "") + value


def _canonical_number(sign: str, body: str) -> str:
    negative = sign in _MINUS_SIGNS
    had_space_groups = bool(_SPACE_RE.search(body))
    compact = _ascii_digits(_SPACE_RE.sub("", body))

    if _MINUS_RE.search(compact):
        # Preserve hyphen-joined sequences such as ISO dates (2026-05-12) or NIPs.
        return _with_sign(_MINUS_RE.sub("-", compact), negative)

    commas = compact.count(",")
    dots = compact.count(".")

    if commas and dots:
        decimal_sep = "," if compact.rfind(",") > compact.rfind(".") else "."
        group_sep = "." if decimal_sep == "," else ","
        integer_part, fraction = compact.rsplit(decimal_sep, 1)
        integer = integer_part.replace(group_sep, "").lstrip("0") or "0"
        fraction = fraction.rstrip("0")
        value = integer + (f".{fraction}" if fraction else "")
        return _with_sign(value, negative)

    separator = "," if commas else "." if dots else None
    if separator is None:
        integer = compact.lstrip("0") or "0"
        return _with_sign(integer, negative)

    if compact.count(separator) > 1:
        parts = compact.split(separator)
        if 1 <= len(parts[0]) <= 3 and all(len(part) == 3 for part in parts[1:]):
            integer = "".join(parts).lstrip("0") or "0"
            return _with_sign(integer, negative)
        # Preserve multi-separator non-thousands tokens such as DD.MM.YYYY dates or versions.
        return _with_sign(compact, negative)

    integer_part, fraction = compact.split(separator, 1)
    integer = integer_part.lstrip("0") or "0"

    if had_space_groups or len(fraction) != 3:
        fraction = fraction.rstrip("0")
        value = integer + (f".{fraction}" if fraction else "")
        return _with_sign(value, negative)

    # A single punctuation separator followed by exactly three digits is
    # locale-sensitive (for example 12,500 or 12.500). Keep the separator
    # instead of guessing whether it is a decimal or thousands marker.
    if integer == "0" and not any(char != "0" for char in fraction):
        return "0"
    value = f"{integer}{separator}{fraction}"
    return _with_sign(value, negative)


def number_tokens(value: str) -> list[str]:
    tokens: list[str] = []
    for match in _NUMBER_RE.finditer(str(value or "")):
        tokens.append(_canonical_number(match.group("sign"), match.group("body")))
    return tokens


def _number_spans(value: str) -> list[tuple[int, int]]:
    return [match.span() for match in _NUMBER_RE.finditer(value)]
