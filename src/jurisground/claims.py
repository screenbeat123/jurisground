from __future__ import annotations

from collections.abc import Collection

from .normalize import content_stems


def _support_ratio(claim_tokens: list[str], evidence_tokens: Collection[str]) -> float:
    if not claim_tokens:
        return 0.0
    supported = sum(1 for token in claim_tokens if token in evidence_tokens)
    return supported / len(claim_tokens)


def claim_support(claim: str, evidence: str) -> float:
    claim_tokens = content_stems(claim)
    evidence_tokens = set(content_stems(evidence))
    return _support_ratio(claim_tokens, evidence_tokens)
