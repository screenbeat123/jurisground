import pytest

from jurisground import Claim, Policy, Source, verify_claim
from jurisground.normalize import content_stems
from jurisground.numbers import number_tokens


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Umowę zawarto dnia 12.05.2026 r.", ["12.05.2026"]),
        ("Date: 01.01.2020.", ["01.01.2020"]),
        ("Version 1.2.3 was deployed.", ["1.2.3"]),
        ("The contract was signed on 2026-05-12.", ["2026-05-12"]),
        ("NIP 123-456-32-18", ["123-456-32-18"]),
        ("00-950 Warszawa", ["00-950"]),
        ("12.05.2026-21.05.2026", ["12.05.2026-21.05.2026"]),
        ("100-word summary", ["100"]),
        ("100.000x", []),
        ("12.05.2026x", []),
        ("100-200x", []),
    ],
)
def test_dates_and_hyphenated_numeric_sequences_are_preserved(raw, expected):
    assert number_tokens(raw) == expected


def test_falsified_polish_dot_date_fails():
    source = "Umowę zawarto dnia 12.05.2026 r. w Warszawie przez strony."
    claim = "Umowę zawarto dnia 21.05.2026 r. w Warszawie przez strony."
    result = verify_claim(Claim("C1", claim, source, ("S1",)), [Source("S1", source)])
    codes = {finding.code for finding in result.findings}

    assert result.status == "fail"
    assert result.claim_numbers == ["21.05.2026"]
    assert result.evidence_numbers == ["12.05.2026"]
    assert {"number_not_in_quote", "number_not_in_source", "number_not_in_evidence"} <= codes


def test_falsified_iso_date_fails_both_numeric_and_lexical_checks():
    source = "The contract was signed on 2026-05-12."
    claim = "The contract was signed on 2026-11-29."
    result = verify_claim(Claim("C1", claim, source, ("S1",)), [Source("S1", source)])
    codes = {finding.code for finding in result.findings}

    assert result.status == "fail"
    assert result.claim_numbers == ["2026-11-29"]
    assert result.evidence_numbers == ["2026-05-12"]
    assert {"number_not_in_quote", "number_not_in_source", "number_not_in_evidence"} <= codes
    assert content_stems("2026-05-12") != content_stems("2026-11-29")
    assert content_stems("art. 106gba") != content_stems("art. 106gbc")


def test_falsified_iso_date_still_fails_when_numeric_checks_are_disabled():
    source = "The contract was signed on 2026-05-12."
    result = verify_claim(
        Claim("C1", "2026-11-29", source, ("S1",)),
        [Source("S1", source)],
        Policy(require_numbers_in_quote=False, require_numbers_in_source=False),
    )

    assert result.status == "fail"
    assert result.claim_support == 0.0
    assert "claim_not_supported" in {finding.code for finding in result.findings}


def test_falsified_nip_segment_fails():
    source = "Spółka posługuje się numerem NIP 123-456-32-18 zgodnie z wpisem."
    claim = "Spółka posługuje się numerem NIP 123-456-99-99 zgodnie z wpisem."
    result = verify_claim(Claim("C1", claim, source, ("S1",)), [Source("S1", source)])

    assert result.status == "fail"
    assert result.claim_numbers == ["123-456-99-99"]
    assert result.evidence_numbers == ["123-456-32-18"]


@pytest.mark.parametrize(
    ("source_date", "partial_quote"),
    [
        ("The contract was signed on 2026-05-12.", "The contract was signed on 2026"),
        ("Umowę zawarto dnia 12.05.2026 r.", "Umowę zawarto dnia 12.05"),
    ],
)
def test_partial_date_prefix_cannot_become_evidence(source_date, partial_quote):
    source = f"{source_date} Another entry mentions 2026 and 12.05."
    result = verify_claim(Claim("C1", partial_quote, partial_quote, ("S1",)), [Source("S1", source)])

    assert result.status == "fail"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("The balance was \uff0d100 EUR.", ["-100"]),
        ("The balance was \uff0b100 EUR.", ["100"]),
        ("The balance was \ufe63100 EUR.", ["-100"]),
        ("\uff10\uff10\uff11\uff10\uff10", ["100"]),
        ("-\uff10", ["0"]),
        ("\uff0d\uff10,000", ["0"]),
        ("\u0661\u0660\u0660", ["100"]),
        ("PLN 92\u2009250,00", ["92250"]),
        ("PLN 92\u2007250,00", ["92250"]),
        ("PLN 92\u200a250,00", ["92250"]),
    ],
)
def test_unicode_signs_digits_and_typographic_spaces_normalize_consistently(raw, expected):
    assert number_tokens(raw) == expected


def test_fullwidth_minus_cannot_lose_negative_sign():
    source = "The account balance was \uff0d100 EUR."
    result = verify_claim(
        Claim("C1", "The account balance was 100 EUR.", source, ("S1",)),
        [Source("S1", source)],
    )
    codes = {finding.code for finding in result.findings}

    assert result.status == "fail"
    assert result.claim_numbers == ["100"]
    assert result.evidence_numbers == ["-100"]
    assert {"number_not_in_quote", "number_not_in_source", "number_not_in_evidence"} <= codes


def test_fullwidth_minus_and_digits_match_ascii_quote_without_false_mismatch():
    source = "The account balance was \uff0d\uff11\uff10\uff10 EUR."
    quote = "The account balance was -100 EUR."
    result = verify_claim(Claim("C1", quote, quote, ("S1",)), [Source("S1", source)])

    assert result.status == "pass"
    assert result.match_method == "normalized"
    assert result.quote_numbers == result.evidence_numbers == ["-100"]
    assert result.matched_text == source


def test_fullwidth_minus_blocks_partial_unsigned_boundary():
    source = "\uff0d100 EUR was the account balance. Another fee was EUR 100."
    quote = "100 EUR was the account balance"
    result = verify_claim(Claim("C1", quote, quote, ("S1",)), [Source("S1", source)])

    assert result.status == "fail"


@pytest.mark.parametrize("space", ["\u2009", "\u2007", "\u200a"])
def test_typographic_thousands_space_matches_ascii_space_quote(space):
    source = f"The invoice total was PLN 92{space}250,00."
    quote = "The invoice total was PLN 92 250,00."
    result = verify_claim(Claim("C1", quote, quote, ("S1",)), [Source("S1", source)])

    assert result.status == "pass"
    assert result.match_method == "normalized"
    assert result.quote_numbers == result.evidence_numbers == ["92250"]
    assert result.matched_text == source


def test_whitespace_padding_cannot_bypass_claim_expansion_check():
    source = "The inspection found moisture around the window frame and recommended further testing."
    claim = (
        "The inspection found moisture around the window frame and recommended further testing, "
        "and therefore the defendant must immediately pay all repair expenses."
    )
    padded_quote = ("   " * 30) + source + ("   " * 30)
    result = verify_claim(Claim("C1", claim, padded_quote, ("S1",)), [Source("S1", source)])

    assert result.status == "fail"
    assert "claim_expands_quote" in {finding.code for finding in result.findings}


def test_custom_min_quote_chars_below_ten_allows_exact_short_quote():
    source = "Stosuje się art. 471 k.c."
    result = verify_claim(
        Claim("C1", "art. 471", "art. 471", ("S1",)),
        [Source("S1", source)],
        Policy(min_quote_chars=5),
    )

    assert result.status == "pass"
    assert result.match_method == "exact"
    assert result.matched_text == "art. 471"
    assert source[result.matched_start:result.matched_end] == "art. 471"


@pytest.mark.parametrize("quote", ["art.    471", "a\u00ad\u00ad\u00ad\u00ad\u00ad\u00ad\u00ad\u00ad\u00ad\u00adb"])
def test_quote_shorter_than_min_after_normalization_is_unverified(quote):
    source = "Stosuje się art. 471 k.c. oraz ab."
    result = verify_claim(Claim("C1", "art. 471", quote, ("S1",)), [Source("S1", source)])

    assert result.status == "unverified"
    assert {finding.code for finding in result.findings} == {"quote_too_short"}


def test_nonpositive_min_quote_chars_still_rejects_empty_quote():
    source = "The court dismissed the claim."
    result = verify_claim(
        Claim("C1", "Claim dismissed.", "   ", ("S1",)),
        [Source("S1", source)],
        Policy(min_quote_chars=0),
    )

    assert result.status == "unverified"
    assert {finding.code for finding in result.findings} == {"quote_too_short"}


def test_fuzzy_anchors_ignore_missing_ocr_typo_tokens_on_large_page():
    filler = "Unrelated archival paragraph describing historical procedures without matching terms. " * 1200
    target = "The claimant submitted contractor invoice regarding structural warranty agreement covering residential building repairs."
    typo_quote = "The clainant subrnitted contract0r inv0ice regarding structural warranty agreement covering residential building repairs."
    source = filler + "alpha beta " + target + " " + filler

    result = verify_claim(
        Claim("C1", target, typo_quote, ("S1",)),
        [Source("S1", source, is_ocr=True)],
        Policy(ocr_quote_threshold=0.90),
    )

    assert result.status == "pass"
    assert result.match_method == "fuzzy"
    assert result.quote_score >= 0.95
    assert source[result.matched_start:result.matched_end] == result.matched_text
