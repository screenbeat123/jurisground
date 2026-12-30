from __future__ import annotations

from .claims import _support_ratio
from .legal import _citation_fields, _citation_mismatches, parse_polish_citations
from .models import Claim, ClaimResult, Finding, Policy, Source
from .normalize import content_stems, normalize_text
from .numbers import number_tokens
from .quotes import _PageCache, _QuoteMatch, _significant_symbols, quote_matches


def _source_map(sources: list[Source]) -> dict[str, Source]:
    mapping: dict[str, Source] = {}
    for source in sources:
        if source.id in mapping:
            raise ValueError(f"Duplicate source id: {source.id!r}")
        mapping[source.id] = source
    return mapping


def _below_threshold_metric(value: float, threshold: float) -> float:
    for digits in (3, 4, 5, 6):
        rounded = round(value, digits)
        if rounded < threshold:
            return rounded
    return value


class _BatchContext:
    def __init__(self, sources: list[Source]):
        self.source_by_id = _source_map(sources)
        self._page_caches: dict[tuple[str, int], _PageCache] = {}
        self._source_numbers: dict[str, list[str]] = {}
        self._source_stems: dict[str, frozenset[str]] = {}

    def page_cache(self, source_id: str, page_index: int, page_text: str) -> _PageCache:
        key = (source_id, page_index)
        cache = self._page_caches.get(key)
        if cache is None:
            cache = _PageCache(page_text)
            self._page_caches[key] = cache
        return cache

    def source_numbers(self, source: Source) -> list[str]:
        cached = self._source_numbers.get(source.id)
        if cached is None:
            numbers: list[str] = []
            for page_index, page_text in enumerate(source.page_texts(), start=1):
                numbers.extend(self.page_cache(source.id, page_index, page_text).numbers())
            cached = numbers
            self._source_numbers[source.id] = cached
        return cached

    def source_stems(self, source: Source) -> frozenset[str]:
        cached = self._source_stems.get(source.id)
        if cached is None:
            stems: set[str] = set()
            for page_index, page_text in enumerate(source.page_texts(), start=1):
                stems.update(self.page_cache(source.id, page_index, page_text).stems())
            cached = frozenset(stems)
            self._source_stems[source.id] = cached
        return cached


def _verify_claim_with_context(claim: Claim, context: _BatchContext, policy: Policy) -> ClaimResult:
    source_by_id = context.source_by_id
    findings: list[Finding] = []

    normalized_claim = normalize_text(claim.text)
    if not normalized_claim:
        findings.append(Finding("empty_claim", "Claim text is empty after normalization."))
        return ClaimResult(claim.id, "unverified", findings=findings)
    claim_stems = content_stems(claim.text)
    if not claim_stems:
        findings.append(Finding("no_claim_content", "Claim has no usable tokens for lexical comparison."))
        return ClaimResult(claim.id, "unverified", findings=findings)

    if not claim.source_ids:
        findings.append(Finding("missing_source_ids", "Claim has no cited source IDs."))
        return ClaimResult(claim.id, "unverified", findings=findings)

    unique_source_ids = list(dict.fromkeys(claim.source_ids))
    cited = [source_by_id[source_id] for source_id in unique_source_ids if source_id in source_by_id]
    missing = [source_id for source_id in unique_source_ids if source_id not in source_by_id]
    if missing:
        findings.append(Finding("unknown_source_id", "One or more cited source IDs are unavailable.", details={"ids": missing}))
    if not cited:
        return ClaimResult(claim.id, "unverified", findings=findings)

    normalized_quote = normalize_text(claim.quote)
    min_quote_chars = max(1, policy.min_quote_chars)
    if len(normalized_quote) < min_quote_chars:
        findings.append(Finding("quote_too_short", "Quote is missing or too short to verify."))
        return ClaimResult(claim.id, "unverified", findings=findings)

    claim_numbers = number_tokens(claim.text)
    quote_numbers = number_tokens(claim.quote)

    page_limit = None if policy.require_numbers_in_source else 1
    matches = quote_matches(
        claim.quote, cited, per_page_limit=page_limit,
        require_numeric_boundaries=policy.require_numbers_in_source,
        min_quote_chars=min_quote_chars,
        page_cache_getter=context.page_cache,
    )

    def threshold_for(candidate) -> float:
        source = source_by_id.get(candidate.source_id or "")
        return policy.ocr_quote_threshold if (source and source.is_ocr) else policy.quote_threshold

    quote_symbols = _significant_symbols(claim.quote)
    verified_matches = [
        candidate for candidate in matches
        if candidate.text is not None and candidate.score >= threshold_for(candidate)
    ]
    symbol_matches = [
        candidate for candidate in verified_matches
        if _significant_symbols(candidate.text or "") == quote_symbols
    ]
    candidate_pool = symbol_matches or verified_matches
    if policy.require_numbers_in_source:
        numeric_matches = [
            candidate for candidate in candidate_pool
            if number_tokens(candidate.text or "") == quote_numbers
        ]
    else:
        numeric_matches = []

    if numeric_matches:
        match = numeric_matches[0]
    elif candidate_pool:
        match = candidate_pool[0]
    else:
        match = matches[0] if matches else _QuoteMatch()

    matched_source = source_by_id.get(match.source_id or "")
    quote_threshold = policy.ocr_quote_threshold if (matched_source and matched_source.is_ocr) else policy.quote_threshold
    quote_verified = match.text is not None and match.score >= quote_threshold
    reported_quote_score = (
        round(match.score, 3)
        if quote_verified
        else _below_threshold_metric(match.score, quote_threshold)
    )
    if not quote_verified:
        findings.append(Finding(
            "quote_not_found",
            "The quoted text could not be verified in the cited source material.",
            details={"score": reported_quote_score, "threshold": quote_threshold},
        ))
    else:
        evidence_symbols = _significant_symbols(match.text or "")
        if quote_symbols != evidence_symbols:
            findings.append(Finding(
                "quote_symbol_mismatch",
                "The quote's symbols differ from the matched source fragment.",
                details={"quote_symbols": quote_symbols, "evidence_symbols": evidence_symbols},
            ))

    claim_legal_citation = None
    evidence_legal_citation = None
    if policy.require_legal_citation_match and quote_verified:
        claim_citations = parse_polish_citations(claim.text)
        if not claim_citations:
            findings.append(Finding(
                "legal_citation_missing",
                "The claim has no supported Polish statutory citation to bind to evidence.",
            ))
        elif len(claim_citations) > 1:
            findings.append(Finding(
                "legal_citation_ambiguous",
                "The claim contains more than one Polish statutory citation.",
                details={"citations": [citation.raw for citation in claim_citations]},
            ))
        else:
            claim_citation = claim_citations[0]
            claim_legal_citation = _citation_fields(claim_citation)
            if (
                not matched_source
                or not matched_source.legal_citation
                or not matched_source.legal_citation.strip()
            ):
                findings.append(Finding(
                    "legal_evidence_citation_missing",
                    "The matched source has no legal-citation metadata.",
                ))
            else:
                evidence_value = matched_source.legal_citation.strip()
                evidence_citations = parse_polish_citations(evidence_value)
                exact_metadata = (
                    len(evidence_citations) == 1
                    and evidence_citations[0].start == 0
                    and evidence_citations[0].end == len(evidence_value)
                )
                if not exact_metadata:
                    findings.append(Finding(
                        "legal_evidence_citation_invalid",
                        "The matched source legal-citation metadata must be exactly one supported citation.",
                        details={"value": matched_source.legal_citation},
                    ))
                else:
                    evidence_citation = evidence_citations[0]
                    evidence_legal_citation = _citation_fields(evidence_citation)
                    mismatches = _citation_mismatches(claim_citation, evidence_citation)
                    if mismatches:
                        findings.append(Finding(
                            "legal_citation_mismatch",
                            "The claim citation does not match the legal unit attached to the evidence.",
                            details={
                                "fields": mismatches,
                                "claim": claim_legal_citation,
                                "evidence": evidence_legal_citation,
                            },
                        ))

    quote_support = _support_ratio(claim_stems, set(content_stems(claim.quote)))
    if len(cited) == 1:
        source_stems = context.source_stems(cited[0])
        source_numbers = list(context.source_numbers(cited[0]))
    else:
        combined_stems: set[str] = set()
        source_numbers = []
        for source in cited:
            combined_stems.update(context.source_stems(source))
            source_numbers.extend(context.source_numbers(source))
        source_stems = combined_stems
    source_support = _support_ratio(claim_stems, source_stems)

    evidence_numbers = number_tokens(match.text) if quote_verified else None
    quote_number_set = set(quote_numbers)
    source_number_set = set(source_numbers)

    if policy.require_numbers_in_quote:
        missing_quote_numbers = [n for n in claim_numbers if n not in quote_number_set]
        if missing_quote_numbers:
            findings.append(Finding(
                "number_not_in_quote",
                "A numeric fact in the claim is not present in the supporting quote.",
                details={"numbers": missing_quote_numbers},
            ))
    if policy.require_numbers_in_source:
        missing_source_numbers = [n for n in claim_numbers if n not in source_number_set]
        if missing_source_numbers:
            findings.append(Finding(
                "number_not_in_source",
                "A numeric fact in the claim is not present in the cited source material.",
                details={"numbers": missing_source_numbers},
            ))

        if evidence_numbers is not None:
            if quote_numbers != evidence_numbers:
                findings.append(Finding(
                    "quote_number_mismatch",
                    "The quote's numeric sequence differs from the matched source fragment.",
                    details={"quote_numbers": quote_numbers, "evidence_numbers": evidence_numbers},
                ))
            evidence_number_set = set(evidence_numbers)
            missing_evidence_numbers = [n for n in claim_numbers if n not in evidence_number_set]
            if missing_evidence_numbers:
                findings.append(Finding(
                    "number_not_in_evidence",
                    "A numeric fact in the claim is absent from the matched source fragment.",
                    details={"numbers": missing_evidence_numbers},
                ))

    reported_claim_support = round(quote_support, 3)
    if quote_support == 0.0 or quote_support < policy.min_claim_support:
        detail_support = (
            _below_threshold_metric(quote_support, policy.min_claim_support)
            if quote_support < policy.min_claim_support
            else reported_claim_support
        )
        reported_claim_support = detail_support
        findings.append(Finding(
            "claim_not_supported",
            "The claim has insufficient lexical support in the cited quote.",
            details={"support": detail_support, "threshold": policy.min_claim_support},
        ))

    if (
        len(normalized_claim) > max(120, len(normalized_quote) * policy.max_expansion_ratio)
        and quote_support < policy.min_expansion_support
    ):
        expansion_support = _below_threshold_metric(quote_support, policy.min_expansion_support)
        if reported_claim_support >= policy.min_expansion_support:
            reported_claim_support = expansion_support
        findings.append(Finding(
            "claim_expands_quote",
            "The claim materially expands beyond the cited quotation.",
            details={"support": expansion_support, "threshold": policy.min_expansion_support},
        ))

    status = "fail" if findings else "pass"
    return ClaimResult(
        claim_id=claim.id,
        status=status,
        matched_source_id=match.source_id,
        matched_page=match.page,
        quote_score=reported_quote_score,
        matched_text=match.text if quote_verified else None,
        matched_start=match.start if quote_verified else None,
        matched_end=match.end if quote_verified else None,
        match_method=match.method if quote_verified else None,
        claim_support=reported_claim_support,
        source_support=round(source_support, 3),
        claim_numbers=claim_numbers,
        quote_numbers=quote_numbers,
        source_numbers=source_numbers,
        evidence_numbers=evidence_numbers,
        claim_legal_citation=claim_legal_citation,
        evidence_legal_citation=evidence_legal_citation,
        findings=findings,
    )


def verify_claim(claim: Claim, sources: list[Source], policy: Policy | None = None) -> ClaimResult:
    return _verify_claim_with_context(claim, _BatchContext(sources), policy or Policy())


def verify_batch(claims: list[Claim], sources: list[Source], policy: Policy | None = None) -> dict:
    context = _BatchContext(sources)
    if not claims:
        return {
            "status": "unverified",
            "summary": {"total": 0, "pass": 0, "fail": 0, "unverified": 0},
            "claims": [],
        }

    active_policy = policy or Policy()
    results = [_verify_claim_with_context(claim, context, active_policy) for claim in claims]
    if any(result.status == "fail" for result in results):
        status = "fail"
    elif any(result.status == "unverified" for result in results):
        status = "unverified"
    else:
        status = "pass"
    return {
        "status": status,
        "summary": {
            "total": len(results),
            "pass": sum(result.status == "pass" for result in results),
            "fail": sum(result.status == "fail" for result in results),
            "unverified": sum(result.status == "unverified" for result in results),
        },
        "claims": [result.to_dict() for result in results],
    }
