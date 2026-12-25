from __future__ import annotations

import re
import unicodedata

_PLUS_SIGNS = frozenset({"+", "\u207a", "\u208a", "\ufb29", "\ufe62", "\uff0b"})
_MINUS_SIGNS = frozenset({"-", "\u207b", "\u208b", "\u2212", "\ufe63", "\uff0d"})
_SIGN_CHARS = _PLUS_SIGNS | _MINUS_SIGNS

_PLUS_CLASS = "".join(re.escape(ch) for ch in sorted(_PLUS_SIGNS))
_MINUS_CLASS = "".join(re.escape(ch) for ch in sorted(_MINUS_SIGNS))
_SIGN_CLASS = _PLUS_CLASS + _MINUS_CLASS

_CURRENCY_CODES = r"(?:pln|eur|usd|chf|gbp|czk|sek|nok|dkk|cad|aud|jpy|z[łl])"
_SPACE = r"[ \t\n\r\u00a0\u2000-\u200a\u202f\u3000]+"
_SPACE_RE = re.compile(_SPACE)
_MINUS_RE = re.compile(rf"[{_MINUS_CLASS}]")
_RAW_NORMALIZE_TRIGGER_RE = re.compile(r"[\t\n\r\x0b\x0c\x1c-\x1f]|  ")

_GROUPED_ATOM = r"\d{1,3}(?: \d{3})+(?:[.,]\d+)?"
_HYPHEN_ATOM = rf"(?:{_GROUPED_ATOM}|\d+(?:[.,]\d+)*)"
_NON_CURRENCY_WORD = rf"(?!{_CURRENCY_CODES}(?!\w))\w"
_BAD_TAIL = (
    rf"{_NON_CURRENCY_WORD}"
    rf"|[.,/:]\d"
    rf"|[{_MINUS_CLASS}]\d"
    rf"| \d{{3}}(?: \d{{3}})*(?:[.,]\d+)?{_NON_CURRENCY_WORD}"
)

_NUMBER_RE = re.compile(
    rf"(?:"
    rf"(?P<prefix>(?<!\w){_CURRENCY_CODES})(?P<sign>[{_SIGN_CLASS}]?)"
    rf"|(?P<plusop>(?<=\d)[{_PLUS_CLASS}])(?P<sign_op>)"
    rf"|(?<![\w{_SIGN_CLASS}])(?<!\d[.,/:])(?P<sign_plain>[{_SIGN_CLASS}]?)"
    rf")(?P<body>"
    rf"(?:{_HYPHEN_ATOM}(?:[{_MINUS_CLASS}]{_HYPHEN_ATOM})+"
    rf"|{_GROUPED_ATOM}"
    rf"|\d+(?:/\d+)+"
    rf"|\d+(?::\d+)+"
    rf"|\d{{1,3}}(?:,\d{{3}})+\.\d+"
    rf"|\d{{1,3}}(?:\.\d{{3}})+,\d+"
    rf"|\d{{1,3}}(?:,\d{{3}}){{2,}}"
    rf"|\d{{1,3}}(?:\.\d{{3}}){{2,}}"
    rf"|\d+(?:\.\d+){{2,}}"
    rf"|\d+(?:,\d+){{2,}}"
    rf"|\d+(?:[.,]\d+)?"
    rf"|(?<![\w.,])\.\d+"
    rf"))(?!{_BAD_TAIL})",
    re.IGNORECASE,
)

_PUNCT_MAP = {
    "\uff0e": ".",
    "\uff0c": ",",
    "\uff0f": "/",
    "\uff1a": ":",
}


def _clean_for_numbers(value: str) -> tuple[str, list[tuple[int, int]] | None]:
    if not value:
        return "", None
    if value.isascii() and not _RAW_NORMALIZE_TRIGGER_RE.search(value):
        return value, None

    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    index = 0
    length = len(value)
    while index < length:
        ch = value[index]
        if ch == "\u00ad":
            index += 1
            continue
        if ch.isspace():
            start = index
            index += 1
            while index < length and (value[index].isspace() or value[index] == "\u00ad"):
                index += 1
            chars.append(" ")
            spans.append((start, index))
            continue
        mapped = _PUNCT_MAP.get(ch, ch)
        chars.append(mapped)
        spans.append((index, index + 1))
        index += 1
    return "".join(chars), spans


def _iter_number_matches(value: str):
    cleaned, spans = _clean_for_numbers(value)
    if not cleaned:
        return
    for match in _NUMBER_RE.finditer(cleaned):
        sign = match.group("sign") or match.group("sign_plain") or ""
        body = match.group("body")
        body_start = match.start("body")
        start = body_start - len(sign)
        end = match.end("body")
        if spans is None:
            raw_start, raw_end = start, end
        else:
            raw_start = spans[start][0]
            raw_end = spans[end - 1][1]
        yield raw_start, raw_end, sign, body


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
        return _with_sign(_MINUS_RE.sub("-", compact), negative)

    if "/" in compact or ":" in compact:
        return _with_sign(compact, negative)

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
        first = parts[0]
        if (
            1 <= len(first) <= 3
            and first != "0"
            and not (len(first) > 1 and first.startswith("0"))
            and all(len(part) == 3 for part in parts[1:])
        ):
            integer = "".join(parts).lstrip("0") or "0"
            return _with_sign(integer, negative)
        return _with_sign(compact, negative)

    integer_part, fraction = compact.split(separator, 1)
    if not integer_part:
        fraction = fraction.rstrip("0")
        value = f"0.{fraction}" if fraction else "0"
        return _with_sign(value, negative)

    integer = integer_part.lstrip("0") or "0"

    if had_space_groups or len(fraction) != 3 or len(integer) > 3:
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
    return [
        _canonical_number(sign, body)
        for _, _, sign, body in _iter_number_matches(str(value or ""))
    ]


def _number_spans(value: str) -> list[tuple[int, int]]:
    return [(start, end) for start, end, _, _ in _iter_number_matches(value)]
