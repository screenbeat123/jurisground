from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher

from .models import Source
from .normalize import content_stems, normalize_text
from .numbers import (
    _MINUS_SIGNS,
    _PLUS_SIGNS,
    _SIGN_CHARS,
    _number_spans,
    number_tokens,
)

_MAX_WINDOWS = 900
_REFINEMENT_BUDGET = 160
_MAX_ANCHOR_POSITIONS = 120
_NUMERIC_WINDOW_BUDGET = _MAX_WINDOWS // 3
_ASCII_NONSPACE_RE = re.compile(r"\S+")
_SIGNIFICANT_SYMBOLS_RE = re.compile(r"<=|>=|!=|[<>≤≥≠=%‰€$£¥±§]")
_TOKEN_RE = re.compile(r"[\w-]+|<=|>=|!=|[<>≤≥≠=%‰€$£¥±§]", flags=re.UNICODE)
_NUMERIC_SEPARATORS = frozenset({".", ",", "/", ":"})


def _significant_symbols(value: str) -> list[str]:
    return _SIGNIFICANT_SYMBOLS_RE.findall(normalize_text(value))


def _has_word_boundaries(source: str, start: int, end: int) -> bool:
    if start > 0 and source[start].isalnum() and source[start - 1].isalnum():
        return False
    if end < len(source):
        if unicodedata.combining(source[end]):
            return False
        if source[end - 1].isalnum() and source[end].isalnum():
            return False
    return True


@dataclass(frozen=True)
class _QuoteMatch:
    source_id: str | None = None
    page: int | None = None
    score: float = 0.0
    start: int | None = None
    end: int | None = None
    text: str | None = None
    method: str | None = None


class _NumericBoundaries:
    def __init__(self, source: str):
        self.source = source
        self.spans = _number_spans(source)
        self.starts = [start for start, _ in self.spans]

    def cuts_number(self, position: int) -> bool:
        index = bisect_right(self.starts, position) - 1
        return index >= 0 and self.spans[index][0] < position < self.spans[index][1]

    def accepts(self, start: int, end: int) -> bool:
        if self.cuts_number(start) or self.cuts_number(end):
            return False

        # A cut can also create a number where the full source has an identifier
        # or an unsupported continuation, so it has no parsed numeric span.
        source = self.source
        body_start = start + (source[start:start + 1] in _SIGN_CHARS)
        if start > 0 and body_start < len(source) and source[body_start].isdecimal():
            previous = source[start - 1]
            if previous.isalnum() or previous == "_" or previous in _SIGN_CHARS:
                return False
            if start > 1 and previous in _NUMERIC_SEPARATORS and source[start - 2].isdecimal():
                return False
        if 0 < end < len(source):
            if source[end - 1].isdecimal():
                if source[end].isalnum() or source[end] == "_":
                    return False
                if (source[end] in _NUMERIC_SEPARATORS or source[end] in _MINUS_SIGNS) and source[end + 1:end + 2].isdecimal():
                    return False
            if (
                end > 1
                and (source[end - 1] in _NUMERIC_SEPARATORS or source[end - 1] in _MINUS_SIGNS)
                and source[end - 2].isdecimal()
                and source[end].isdecimal()
            ):
                return False
        return True


def _normalization_clusters(value: str):
    index = 0
    length = len(value)
    while index < length:
        ch = value[index]
        if ord(ch) < 128 and (index + 1 == length or ord(value[index + 1]) < 128):
            yield index, index + 1, ch
            index += 1
            continue

        start = index
        index += 1

        while index < length:
            next_char = value[index]
            if unicodedata.combining(next_char):
                index += 1
                continue

            chunk = value[start:index]
            together = unicodedata.normalize("NFKC", chunk + next_char)
            separate = (
                unicodedata.normalize("NFKC", chunk)
                + unicodedata.normalize("NFKC", next_char)
            )
            if together != separate:
                index += 1
                continue
            break

        yield start, index, value[start:index]


def _normalized_with_spans(value: str) -> tuple[str, list[tuple[int, int]]]:
    if not value:
        return "", []
    if value.isascii():
        lower = value.lower()
        parts: list[str] = []
        spans: list[tuple[int, int]] = []
        prev_end: int | None = None
        for match in _ASCII_NONSPACE_RE.finditer(lower):
            start, end = match.span()
            if prev_end is not None:
                parts.append(" ")
                spans.append((prev_end, start))
            parts.append(match.group(0))
            spans.extend(zip(range(start, end), range(start + 1, end + 1)))
            prev_end = end
        return "".join(parts), spans

    chars: list[str] = []
    spans = []
    pending_space: tuple[int, int] | None = None

    for start, end, chunk in _normalization_clusters(value):
        if end - start == 1 and ord(chunk) < 128:
            piece = chunk.lower()
        else:
            piece = unicodedata.normalize("NFKC", chunk)
            piece = (
                piece.replace("\u00ad", "")
                .replace("\u00a0", " ")
                .replace("\u202f", " ")
                .replace("\u2212", "-")
                .casefold()
            )
        for out in piece:
            if out.isspace():
                if chars:
                    if pending_space is None:
                        pending_space = (start, end)
                    else:
                        pending_space = (pending_space[0], end)
                continue

            if pending_space is not None:
                chars.append(" ")
                spans.append(pending_space)
                pending_space = None

            chars.append(out)
            spans.append((start, end))

    return "".join(chars), spans


def _token_spans_from_normalized(
    value: str,
    normalized: str,
    source_spans: list[tuple[int, int]],
    numeric_boundaries: _NumericBoundaries | None = None,
) -> list[tuple[str, int, int]]:
    spans: list[tuple[str, int, int]] = []
    for match in _TOKEN_RE.finditer(normalized):
        start = source_spans[match.start()][0]
        end = source_spans[match.end() - 1][1]
        # Token normalization drops '+', but evidence must keep a numeric sign.
        if (
            numeric_boundaries
            and start > 0
            and value[start - 1] in _PLUS_SIGNS
            and numeric_boundaries.cuts_number(start)
            and not numeric_boundaries.cuts_number(start - 1)
        ):
            start -= 1
        spans.append((match.group(0), start, end))
    return spans


def _token_spans(value: str, numeric_boundaries: _NumericBoundaries | None = None) -> list[tuple[str, int, int]]:
    normalized, source_spans = _normalized_with_spans(value)
    return _token_spans_from_normalized(value, normalized, source_spans, numeric_boundaries)


class _PageCache:
    __slots__ = (
        "_normalized_spans",
        "_numbers",
        "_numeric_boundaries",
        "_stems",
        "_token_data",
        "raw",
    )

    def __init__(self, raw: str):
        self.raw = raw
        self._normalized_spans: tuple[str, list[tuple[int, int]]] | None = None
        self._numeric_boundaries: _NumericBoundaries | None = None
        self._token_data: dict[
            bool,
            tuple[
                list[tuple[str, int, int]],
                list[str],
                Counter[str],
                dict[str, list[int]],
                dict[str, list[int]],
            ],
        ] = {}
        self._numbers: list[str] | None = None
        self._stems: frozenset[str] | None = None

    def normalized_and_spans(self) -> tuple[str, list[tuple[int, int]]]:
        if self._normalized_spans is None:
            self._normalized_spans = _normalized_with_spans(self.raw)
        return self._normalized_spans

    def numeric_boundaries(self) -> _NumericBoundaries:
        if self._numeric_boundaries is None:
            self._numeric_boundaries = _NumericBoundaries(self.raw)
        return self._numeric_boundaries

    def token_data(
        self, require_numeric_boundaries: bool,
    ) -> tuple[
        list[tuple[str, int, int]],
        list[str],
        Counter[str],
        dict[str, list[int]],
        dict[str, list[int]],
    ]:
        cached = self._token_data.get(require_numeric_boundaries)
        if cached is not None:
            return cached
        normalized, source_spans = self.normalized_and_spans()
        boundaries = self.numeric_boundaries() if require_numeric_boundaries else None
        spans = _token_spans_from_normalized(self.raw, normalized, source_spans, boundaries)
        tokens = [token for token, _, _ in spans]
        counts = Counter(tokens)
        positions: dict[str, list[int]] = {}
        numeric_positions: dict[str, list[int]] = {}
        for index, token in enumerate(tokens):
            positions.setdefault(token, []).append(index)
            first = token[0]
            if first.isdecimal() or first == "-":
                numeric_value = _canonical_numeric_token(token)
                if numeric_value is not None:
                    numeric_positions.setdefault(numeric_value, []).append(index)
        cached = (spans, tokens, counts, positions, numeric_positions)
        self._token_data[require_numeric_boundaries] = cached
        return cached

    def numbers(self) -> list[str]:
        if self._numbers is None:
            self._numbers = number_tokens(self.raw)
        return self._numbers

    def stems(self) -> frozenset[str]:
        if self._stems is None:
            self._stems = frozenset(content_stems(self.raw))
        return self._stems


def _sample_evenly(values: list[int] | list[tuple[int, int]], limit: int):
    if limit <= 0 or not values:
        return []
    if len(values) <= limit:
        return list(values)
    if limit == 1:
        return [values[len(values) // 2]]

    sampled = []
    seen = set()
    for index in range(limit):
        position = round(index * (len(values) - 1) / (limit - 1))
        value = values[position]
        if value not in seen:
            sampled.append(value)
            seen.add(value)
    return sampled


def _canonical_numeric_token(token: str) -> str | None:
    values = number_tokens(token)
    return values[0] if len(values) == 1 else None


def _fuzzy_anchor_positions(quote_tokens: list[str], source_tokens: list[str]) -> list[int]:
    long_tokens = [token for token in quote_tokens if len(token) >= 4]
    if not long_tokens:
        return []
    targets = [
        (len(token), {token[i:i + 3] for i in range(len(token) - 2)})
        for token in long_tokens[:4]
    ]
    positions: list[int] = []
    for index, token in enumerate(source_tokens):
        token_len = len(token)
        if token_len < 4:
            continue
        for target_len, target_grams in targets:
            if abs(token_len - target_len) > max(2, target_len // 4):
                continue
            needed = max(2, len(target_grams) // 2)
            hits = 0
            for i in range(token_len - 2):
                if token[i:i + 3] in target_grams:
                    hits += 1
                    if hits >= needed:
                        positions.append(index)
                        break
            else:
                continue
            break
    return positions


def _numeric_candidate_windows(
    quote_tokens: list[str],
    source_tokens: list[str],
    min_window: int,
    source_numeric_positions: dict[str, list[int]] | None = None,
) -> list[tuple[int, int]]:
    quote_positions: dict[str, list[int]] = {}
    for index, token in enumerate(quote_tokens):
        value = _canonical_numeric_token(token)
        if value is not None:
            quote_positions.setdefault(value, []).append(index)

    if not quote_positions:
        return []

    if source_numeric_positions is not None:
        source_positions = {
            value: source_numeric_positions.get(value, [])
            for value in quote_positions
        }
    else:
        source_positions = {value: [] for value in quote_positions}
        for index, token in enumerate(source_tokens):
            value = _canonical_numeric_token(token)
            if value in source_positions:
                source_positions[value].append(index)

    groups = [
        (len(positions), value, positions)
        for value, positions in source_positions.items()
        if positions
    ]
    groups.sort(key=lambda item: item[0])

    windows: list[tuple[int, int]] = []
    group_count = max(1, len(groups))
    for _, value, positions in groups:
        quote_indices = quote_positions[value]
        per_quote_limit = max(1, _NUMERIC_WINDOW_BUDGET // (group_count * len(quote_indices)))
        for quote_index in quote_indices:
            for source_index in _sample_evenly(positions, per_quote_limit):
                first = source_index - quote_index
                last = first + len(quote_tokens)
                if first < 0 or last > len(source_tokens) or last - first < min_window:
                    continue
                windows.append((first, last))

    deduped = list(dict.fromkeys(windows))
    return deduped[:_NUMERIC_WINDOW_BUDGET]


def _fuzzy_match(source: str, source_spans, source_tokens, target: str, first: int, last: int, score: float) -> _QuoteMatch:
    start = source_spans[first][1]
    end = source_spans[last - 1][2]
    return _QuoteMatch(score=score, start=start, end=end, text=source[start:end], method="fuzzy")


def _boundary_adjustments(radius: int) -> list[int]:
    values = {0, -1, 1}
    step = radius
    while step > 1:
        values.update((-step, step))
        step //= 2
    return sorted(values, key=lambda value: (abs(value), value))


def _refine_fuzzy_match(
    source: str,
    source_spans,
    source_tokens,
    target: str,
    first: int,
    last: int,
    score: float,
    quote_token_count: int,
    min_window: int,
    budget: int,
    numeric_boundaries: _NumericBoundaries | None = None,
    matcher: SequenceMatcher | None = None,
    score_cache: dict[str, float] | None = None,
) -> tuple[_QuoteMatch, int]:
    best = _fuzzy_match(source, source_spans, source_tokens, target, first, last, score)
    used = 0
    radius = max(2, quote_token_count // 5)
    adjustments = _boundary_adjustments(radius)
    if matcher is None:
        matcher = SequenceMatcher(None, "", target, autojunk=False)

    def score_candidate(candidate: str) -> float:
        if score_cache is not None and candidate in score_cache:
            return score_cache[candidate]
        matcher.set_seq1(candidate)
        value = matcher.ratio()
        if score_cache is not None:
            score_cache[candidate] = value
        return value

    for move_first in (True, False, True, False):
        if used >= budget:
            break
        if move_first:
            choices = adjustments if used < budget // 2 else [-2, -1, 1, 2]
            for delta in choices:
                if delta == 0 or used >= budget:
                    continue
                candidate_first = first + delta
                if candidate_first < 0 or last - candidate_first < min_window:
                    continue
                if numeric_boundaries and not numeric_boundaries.accepts(
                    source_spans[candidate_first][1], source_spans[last - 1][2],
                ):
                    continue
                candidate = " ".join(source_tokens[candidate_first:last])
                candidate_score = score_candidate(candidate)
                used += 1
                if candidate_score > best.score:
                    first = candidate_first
                    best = _fuzzy_match(source, source_spans, source_tokens, target, first, last, candidate_score)
        else:
            choices = adjustments if used < budget // 2 else [-2, -1, 1, 2]
            for delta in choices:
                if delta == 0 or used >= budget:
                    continue
                candidate_last = last + delta
                if candidate_last > len(source_spans) or candidate_last - first < min_window:
                    continue
                if numeric_boundaries and not numeric_boundaries.accepts(
                    source_spans[first][1], source_spans[candidate_last - 1][2],
                ):
                    continue
                candidate = " ".join(source_tokens[first:candidate_last])
                candidate_score = score_candidate(candidate)
                used += 1
                if candidate_score > best.score:
                    last = candidate_last
                    best = _fuzzy_match(source, source_spans, source_tokens, target, first, last, candidate_score)

    return best, used


def _fuzzy_matches(
    quote: str, source: str, limit: int | None,
    numeric_boundaries: _NumericBoundaries | None = None,
    page_cache: _PageCache | None = None,
    min_quote_chars: int = 10,
) -> list[_QuoteMatch]:
    quote_tokens = _TOKEN_RE.findall(normalize_text(quote))
    if not quote_tokens:
        return []
    target = " ".join(quote_tokens)
    if len(target) < max(1, min_quote_chars) or not any(ch.isalnum() for ch in target):
        return []
    if page_cache is not None:
        source_spans, source_tokens, source_counts, source_token_positions, source_numeric_positions = (
            page_cache.token_data(numeric_boundaries is not None)
        )
    else:
        source_spans = _token_spans(source, numeric_boundaries)
        source_tokens = [token for token, _, _ in source_spans]
        source_counts = Counter(source_tokens)
        source_token_positions = None
        source_numeric_positions = None

    if not source_spans:
        return []

    n = len(quote_tokens)
    min_window = min(3, n)
    anchor_candidates = {
        token for token in quote_tokens
        if len(token) >= 5 and source_counts[token] > 0
    }
    anchors = set(sorted(
        anchor_candidates,
        key=lambda token: (source_counts[token], -len(token), token),
    )[:4])
    if source_token_positions is not None:
        all_positions = sorted(pos for anchor in anchors for pos in source_token_positions[anchor])
    else:
        all_positions = [i for i, token in enumerate(source_tokens) if token in anchors]
    if not all_positions and len(source_tokens) > _MAX_WINDOWS:
        all_positions = _fuzzy_anchor_positions(quote_tokens, source_tokens)
    positions = _sample_evenly(all_positions, _MAX_ANCHOR_POSITIONS)

    priority_candidates = _numeric_candidate_windows(
        quote_tokens, source_tokens, min_window, source_numeric_positions,
    )
    coverage_candidates: list[tuple[int, int]] = []

    for pos in positions:
        lo = max(0, pos - n)
        hi = min(len(source_spans), pos + 2 * n)
        sizes = {max(min_window, int(n * 0.8)), n, int(n * 1.2) + 1}
        for size in sizes:
            step = max(1, n // 5)
            for off in range(lo, max(lo + 1, hi - size + 1), step):
                coverage_candidates.append((off, min(len(source_spans), off + size)))

    if not coverage_candidates:
        step = max(1, n // 3)
        coverage_candidates = [
            (i, min(len(source_spans), i + n))
            for i in range(0, max(1, len(source_spans) - n + 1), step)
        ]

    priority_candidates = list(dict.fromkeys(priority_candidates))
    priority_set = set(priority_candidates)
    coverage_candidates = [
        bounds for bounds in dict.fromkeys(coverage_candidates)
        if bounds not in priority_set
    ]

    if numeric_boundaries:
        def whole_number_window(bounds: tuple[int, int]) -> bool:
            first, last = bounds
            return numeric_boundaries.accepts(source_spans[first][1], source_spans[last - 1][2])

        priority_candidates = [bounds for bounds in priority_candidates if whole_number_window(bounds)]
        coverage_candidates = [bounds for bounds in coverage_candidates if whole_number_window(bounds)]

    priority_candidates = priority_candidates[:_NUMERIC_WINDOW_BUDGET]
    remaining = _MAX_WINDOWS - len(priority_candidates)
    selected_candidates = priority_candidates + _sample_evenly(coverage_candidates, remaining)

    matcher = SequenceMatcher(None, "", target, autojunk=False)
    score_cache: dict[str, float] = {}
    scored: list[tuple[float, int, int]] = []
    for first, last in selected_candidates:
        candidate = " ".join(source_tokens[first:last])
        score = score_cache.get(candidate)
        if score is None:
            matcher.set_seq1(candidate)
            score = matcher.ratio()
            score_cache[candidate] = score
        scored.append((score, first, last))
        if limit == 1 and score >= 0.985:
            break

    if not scored:
        return []

    separation = max(1, n // 2) if n < 4 else max(2, n // 2)
    seeds: list[tuple[float, int, int]] = []
    seed_starts: list[int] = []
    for score, first, last in sorted(scored, reverse=True):
        idx = bisect_left(seed_starts, first)
        if idx > 0 and first - seed_starts[idx - 1] < separation:
            continue
        if idx < len(seed_starts) and seed_starts[idx] - first < separation:
            continue
        seed_starts.insert(idx, first)
        seeds.append((score, first, last))
        if limit is not None and len(seeds) >= limit:
            break

    remaining_budget = _REFINEMENT_BUDGET
    refined: list[_QuoteMatch] = []
    refine_indices: list[int] = list(range(min(len(seeds), 8)))
    if len(seeds) > 8:
        quote_nums = set(number_tokens(quote))
        if quote_nums:
            extra = [
                idx
                for idx in range(8, len(seeds))
                if quote_nums.issubset(
                    number_tokens(source[source_spans[seeds[idx][1]][1]:source_spans[seeds[idx][2] - 1][2]])
                )
            ]
            refine_indices.extend(extra[:4])
    refine_set = set(refine_indices)
    refine_left = len(refine_set)
    for index, (score, first, last) in enumerate(seeds):
        if index in refine_set:
            budget = remaining_budget // refine_left if refine_left else 0
            refine_left -= 1
            match, used = _refine_fuzzy_match(
                source, source_spans, source_tokens, target, first, last, score, n, min_window, budget,
                numeric_boundaries, matcher, score_cache,
            )
            remaining_budget -= used
        else:
            match = _fuzzy_match(source, source_spans, source_tokens, target, first, last, score)
        refined.append(match)

    return sorted(refined, key=lambda match: match.score, reverse=True)


def _match_texts(
    quote: str, source: str, limit: int | None = 1, *,
    require_numeric_boundaries: bool = False,
    min_quote_chars: int = 10,
    page_cache: _PageCache | None = None,
) -> list[_QuoteMatch]:
    q = normalize_text(quote)
    if not q or len(q) < max(1, min_quote_chars) or not source:
        return []

    if page_cache is None:
        page_cache = _PageCache(source)

    numeric_boundaries = page_cache.numeric_boundaries() if require_numeric_boundaries else None
    exact_matches: list[_QuoteMatch] = []
    start = source.find(quote)
    while start >= 0:
        end = start + len(quote)
        if _has_word_boundaries(source, start, end) and (
            numeric_boundaries is None or numeric_boundaries.accepts(start, end)
        ):
            exact_matches.append(_QuoteMatch(score=1.0, start=start, end=end, text=source[start:end], method="exact"))
            if limit is not None and len(exact_matches) >= limit:
                return exact_matches
        start = source.find(quote, start + 1)
    if exact_matches:
        return exact_matches

    normalized_source, source_spans = page_cache.normalized_and_spans()
    if not normalized_source:
        return []
    normalized_matches: list[_QuoteMatch] = []
    pos = normalized_source.find(q)
    while pos >= 0:
        start = source_spans[pos][0]
        end = source_spans[pos + len(q) - 1][1]
        matched_text = source[start:end]
        if (
            _has_word_boundaries(source, start, end)
            and (numeric_boundaries is None or numeric_boundaries.accepts(start, end))
            and normalize_text(matched_text) == q
        ):
            normalized_matches.append(
                _QuoteMatch(score=1.0, start=start, end=end, text=matched_text, method="normalized")
            )
            if limit is not None and len(normalized_matches) >= limit:
                return normalized_matches
        pos = normalized_source.find(q, pos + 1)
    if normalized_matches:
        return normalized_matches

    return _fuzzy_matches(quote, source, limit, numeric_boundaries, page_cache, min_quote_chars)


def _match_text(quote: str, source: str) -> _QuoteMatch:
    matches = _match_texts(quote, source)
    return matches[0] if matches else _QuoteMatch()


def quote_similarity(quote: str, source: str) -> float:
    return _match_text(quote, source).score


def quote_matches(
    quote: str, sources: list[Source], per_page_limit: int | None = 1, *,
    require_numeric_boundaries: bool = False,
    min_quote_chars: int = 10,
    page_cache_getter: Callable[[str, int, str], _PageCache] | None = None,
) -> list[_QuoteMatch]:
    matches: list[_QuoteMatch] = []
    for source in sources:
        for page_index, page_text in enumerate(source.page_texts(), start=1):
            cache = page_cache_getter(source.id, page_index, page_text) if page_cache_getter else None
            for match in _match_texts(
                quote, page_text, per_page_limit,
                require_numeric_boundaries=require_numeric_boundaries,
                min_quote_chars=min_quote_chars,
                page_cache=cache,
            ):
                if match.text is None:
                    continue
                matches.append(_QuoteMatch(
                    source_id=source.id,
                    page=page_index,
                    score=match.score,
                    start=match.start,
                    end=match.end,
                    text=match.text,
                    method=match.method,
                ))
    return sorted(matches, key=lambda match: match.score, reverse=True)


def best_quote_match(
    quote: str, sources: list[Source], *, require_numeric_boundaries: bool = False,
    min_quote_chars: int = 10,
) -> _QuoteMatch:
    matches = quote_matches(
        quote, sources,
        require_numeric_boundaries=require_numeric_boundaries,
        min_quote_chars=min_quote_chars,
    )
    return matches[0] if matches else _QuoteMatch()
