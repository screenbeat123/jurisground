from __future__ import annotations

import math
from dataclasses import KW_ONLY, asdict, dataclass, field
from typing import Any, Literal

Status = Literal["pass", "fail", "unverified"]


def _check_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError(f"{name} must be a finite number")
    return float(value)


@dataclass(frozen=True)
class Source:
    id: str
    text: str = ""
    pages: tuple[str, ...] = ()
    is_ocr: bool = False
    legal_citation: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str):
            raise TypeError("Source.id must be a string")
        if not isinstance(self.text, str):
            raise TypeError("Source.text must be a string")
        if isinstance(self.pages, (str, bytes)):
            raise TypeError("Source.pages must be a sequence of strings, not a single string")
        if not isinstance(self.is_ocr, bool):
            raise TypeError("Source.is_ocr must be a boolean")
        if self.legal_citation is not None and not isinstance(self.legal_citation, str):
            raise TypeError("Source.legal_citation must be a string or None")

    def page_texts(self) -> tuple[str, ...]:
        return tuple(self.pages) or (self.text,)


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    quote: str = ""
    source_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.id, str):
            raise TypeError("Claim.id must be a string")
        if not isinstance(self.text, str):
            raise TypeError("Claim.text must be a string")
        if not isinstance(self.quote, str):
            raise TypeError("Claim.quote must be a string")
        if isinstance(self.source_ids, (str, bytes)):
            raise TypeError("Claim.source_ids must be a sequence of source IDs, not a single string")


@dataclass(frozen=True)
class Policy:
    quote_threshold: float = 0.965
    ocr_quote_threshold: float = 0.90
    min_claim_support: float = 0.42
    _: KW_ONLY
    max_expansion_ratio: float = 1.45
    min_expansion_support: float = 0.72
    min_quote_chars: int = 10
    require_numbers_in_quote: bool = True
    require_numbers_in_source: bool = True
    require_legal_citation_match: bool = False

    def __post_init__(self) -> None:
        for name in (
            "quote_threshold",
            "ocr_quote_threshold",
            "min_claim_support",
            "min_expansion_support",
        ):
            value = _check_finite_number(getattr(self, name), f"Policy.{name}")
            if not (0.0 <= value <= 1.0):
                raise ValueError(f"Policy.{name} must be between 0.0 and 1.0")
        ratio = _check_finite_number(self.max_expansion_ratio, "Policy.max_expansion_ratio")
        if ratio <= 0.0:
            raise ValueError("Policy.max_expansion_ratio must be greater than 0")
        if isinstance(self.min_quote_chars, bool) or not isinstance(self.min_quote_chars, int):
            raise TypeError("Policy.min_quote_chars must be an integer")
        if self.min_quote_chars < 0:
            raise ValueError("Policy.min_quote_chars must be non-negative")
        for name in (
            "require_numbers_in_quote",
            "require_numbers_in_source",
            "require_legal_citation_match",
        ):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"Policy.{name} must be a boolean")


@dataclass
class Finding:
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ClaimResult:
    claim_id: str
    status: Status
    matched_source_id: str | None = None
    matched_page: int | None = None
    quote_score: float = 0.0
    matched_text: str | None = None
    matched_start: int | None = None
    matched_end: int | None = None
    match_method: str | None = None
    claim_support: float = 0.0
    source_support: float = 0.0
    claim_numbers: list[str] = field(default_factory=list)
    quote_numbers: list[str] = field(default_factory=list)
    source_numbers: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    _: KW_ONLY
    claim_legal_citation: dict[str, str | None] | None = None
    evidence_legal_citation: dict[str, str | None] | None = None
    evidence_numbers: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
