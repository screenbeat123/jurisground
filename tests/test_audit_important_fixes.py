import json
import subprocess
import sys

import pytest

import jurisground.quotes as quotes_module
from jurisground import Claim, Policy, Source, parse_polish_citations, verify_batch, verify_claim
from jurisground.normalize import normalize_text
from jurisground.quotes import _normalized_with_spans


def _run_cli(tmp_path, payload, *, extra_args=()):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "jurisground.cli", str(path), *extra_args],
        capture_output=True,
        timeout=10,
    )


@pytest.mark.parametrize(
    "text",
    [
        "   Simple ASCII   text\twith\nnewlines   ",
        "Artykuł 471 k.c. określa odpowiedzialność dłużnika w kwocie 12 500,00 PLN.",
        "Cafe\u0301   de\u0301ja\u0300\u00a0vu \u00ad Stra\u00dfe of\ufb01ce \u2212100",
        "",
        "   \t\r\n  ",
    ],
)
def test_fast_normalized_with_spans_matches_normalize_text(text):
    normalized, spans = _normalized_with_spans(text)
    assert normalized == normalize_text(text)
    assert len(spans) == len(normalized)
    for start, end in spans:
        assert 0 <= start < end <= len(text)


def test_verify_batch_caches_page_normalization_across_claims(monkeypatch):
    original = quotes_module._normalized_with_spans
    calls = 0

    def counting(value: str):
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(quotes_module, "_normalized_with_spans", counting)
    source_text = "Artykuł 471 kodeksu cywilnego reguluje odpowiedzialność dłużnika. " * 20
    claims = [
        Claim(f"C{i}", "Dłużnik odpowiada za szkodę.", "Brak takiego cytatu w źródle numer " + str(i), ("S1",))
        for i in range(10)
    ]

    result = verify_batch(claims, [Source("S1", source_text)])
    assert result["status"] == "fail"
    assert calls == 1


def test_unmatchable_quote_does_not_repeat_full_source_scan(monkeypatch):
    original = quotes_module._match_texts
    calls = 0

    def counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(quotes_module, "_match_texts", counting)
    result = verify_claim(
        Claim("C1", "Claim dismissed.", "   ---   !!!   ", ("S1",)),
        [Source("S1", pages=("page one text", "page two text", "page three text"))],
        Policy(min_quote_chars=3),
    )
    assert result.status == "fail"
    assert calls == 3


def test_cli_max_bytes_rejects_oversized_and_invalid_limits(tmp_path):
    text = "The court dismissed the claim."
    payload = {
        "sources": [{"id": "S1", "text": text}],
        "claims": [{"id": "C1", "text": text, "quote": text, "source_ids": ["S1"]}],
    }

    too_small = _run_cli(tmp_path, payload, extra_args=("--max-bytes", "32"))
    assert too_small.returncode == 2
    assert too_small.stdout == b""
    assert b"--max-bytes" in too_small.stderr

    invalid_limit = _run_cli(tmp_path, payload, extra_args=("--max-bytes", "0"))
    assert invalid_limit.returncode == 2
    assert invalid_limit.stdout == b""
    assert b"--max-bytes" in invalid_limit.stderr

    enough = _run_cli(tmp_path, payload, extra_args=("--max-bytes", "4096"))
    assert enough.returncode == 0, enough.stderr
    assert json.loads(enough.stdout)["status"] == "pass"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Stosuje się art. 5 lit. a — to podstawa odpowiedzialności.", ["art. 5 lit. a"]),
        ("Stosuje się art. 17a — w zakresie szkody.", ["art. 17a"]),
        ("Stosuje się art. 106gba — nie dotyczy umów.", ["art. 106gba"]),
        ("Stosuje się art. 5 lit. a – to podstawa odpowiedzialności.", ["art. 5 lit. a"]),
        ("Stosuje się art. 17a – w zakresie szkody.", ["art. 17a"]),
        ("Stosuje się art. 106gba – nie dotyczy umów.", ["art. 106gba"]),
        ("Stosuje się art. 5 lit. a — a także art. 6 k.c.", ["art. 5 lit. a", "art. 6 k.c."]),
    ],
)
def test_polish_citations_survive_prose_dashes_before_short_words(text, expected):
    citations = parse_polish_citations(text)
    assert [citation.raw for citation in citations] == expected
    assert [text[citation.start:citation.end] for citation in citations] == expected


@pytest.mark.parametrize(
    "text",
    [
        "art. 5 lit. a-w",
        "art. 5 lit. a - aa",
        "art. 5 lit. a - w",
        "art. 471 — 472",
    ],
)
def test_polish_citation_ranges_remain_rejected(text):
    assert parse_polish_citations(text) == []


def test_duplicate_source_id_is_rejected_in_api_and_cli(tmp_path):
    sources = [Source("S1", "The court dismissed the claim."), Source("S1", "Other text.")]
    claim = Claim("C1", "The court dismissed the claim.", "The court dismissed the claim.", ("S1",))

    with pytest.raises(ValueError, match="Duplicate source id"):
        verify_claim(claim, sources)
    with pytest.raises(ValueError, match="Duplicate source id"):
        verify_batch([claim], sources)

    process = _run_cli(tmp_path, {
        "sources": [
            {"id": "S1", "text": "The court dismissed the claim."},
            {"id": "S1", "text": "Other text."},
        ],
        "claims": [{"id": "C1", "text": "The court dismissed the claim.", "quote": "The court dismissed the claim.", "source_ids": ["S1"]}],
    })
    assert process.returncode == 2
    assert process.stdout == b""
    assert b"sources[1].id" in process.stderr


def test_duplicate_claim_source_ids_are_deduplicated():
    source = Source("S1", "The invoice total was 100 EUR.")
    result = verify_claim(
        Claim("C1", "The invoice total was 100 EUR.", "The invoice total was 100 EUR.", ("S1", "S1", "S1")),
        [source],
    )
    assert result.status == "pass"
    assert result.source_numbers == ["100"]

    missing = verify_claim(
        Claim("C2", "The invoice total was 100 EUR.", "The invoice total was 100 EUR.", ("M1", "M1")),
        [source],
    )
    assert missing.status == "unverified"
    assert missing.findings[0].details["ids"] == ["M1"]


def test_models_reject_string_sequences_and_out_of_range_policy_values():
    with pytest.raises(TypeError, match="Source.pages"):
        Source("S1", pages="page text")
    with pytest.raises(TypeError, match="Claim.source_ids"):
        Claim("C1", "Text", "Quote", source_ids="S1")

    for bad_kwargs in (
        {"quote_threshold": -0.1},
        {"quote_threshold": 1.1},
        {"ocr_quote_threshold": 2.0},
        {"min_claim_support": -0.01},
        {"min_expansion_support": 1.5},
        {"max_expansion_ratio": 0.0},
        {"max_expansion_ratio": -1.0},
        {"min_quote_chars": -1},
        {"quote_threshold": float("nan")},
        {"quote_threshold": float("inf")},
    ):
        with pytest.raises(ValueError):
            Policy(**bad_kwargs)


@pytest.mark.parametrize(
    "policy",
    [
        {"min_quote_chars": 0},
        {"min_quote_chars": -5},
        {"quote_threshold": 1.5},
        {"quote_threshold": -0.1},
        {"ocr_quote_threshold": 2.0},
        {"min_claim_support": -0.1},
        {"min_expansion_support": 1.2},
        {"max_expansion_ratio": 0},
        {"max_expansion_ratio": -1.5},
    ],
)
def test_cli_rejects_out_of_range_policy_values(tmp_path, policy):
    process = _run_cli(tmp_path, {"policy": policy})
    assert process.returncode == 2
    assert process.stdout == b""
    assert process.stderr.startswith(b"jurisground: invalid input: ")


def test_below_threshold_metrics_never_round_up_to_threshold():
    words_ok = [f"word{i:03d}" for i in range(34)]
    words_bad = [f"other{i:03d}" for i in range(47)]
    quote = " ".join(words_ok)
    claim = " ".join(words_ok + words_bad)

    result = verify_claim(
        Claim("C1", claim, quote, ("S1",)),
        [Source("S1", quote)],
        Policy(min_claim_support=0.42),
    )
    assert result.status == "fail"
    finding = next(f for f in result.findings if f.code == "claim_not_supported")
    assert finding.details["support"] < finding.details["threshold"]
    assert result.claim_support < 0.42


def test_decimal_and_dingbat_lexical_scoring_edge_cases():
    quote = "The invoice total was PLN 92 250,00 and rate was 12.5."
    same_amount = verify_claim(
        Claim("C1", "92250", quote, ("S1",)),
        [Source("S1", quote)],
        Policy(require_numbers_in_quote=False, require_numbers_in_source=False),
    )
    assert same_amount.status == "pass"
    assert same_amount.claim_support == 1.0

    wrong_decimal = verify_claim(
        Claim("C2", "12.05", quote, ("S1",)),
        [Source("S1", quote)],
        Policy(require_numbers_in_quote=False, require_numbers_in_source=False),
    )
    assert wrong_decimal.status == "fail"
    assert wrong_decimal.claim_support == 0.0

    wrong_dingbat = verify_claim(
        Claim("C3", "➁", "The recorded value was ➀.", ("S1",)),
        [Source("S1", "The recorded value was ➀.")],
    )
    assert wrong_dingbat.status == "fail"
    assert "claim_not_supported" in {finding.code for finding in wrong_dingbat.findings}


@pytest.mark.parametrize(
    ("claim_text", "typo_quote", "source_text"),
    [
        (
            "odpowiedzialnosc odszkodowawcza",
            "odpowiedzialnosc odszkodowavcza",
            "Zasady dotyczace odpowiedzialnosc odszkodowawcza obowiazuja.",
        ),
        (
            "odszkodowawcza",
            "odszkodowavcza",
            "Zasady dotyczace odpowiedzialnosc odszkodowawcza obowiazuja.",
        ),
    ],
)
def test_fuzzy_matching_supports_one_and_two_word_ocr_quotes(claim_text, typo_quote, source_text):
    result = verify_claim(
        Claim("C1", claim_text, typo_quote, ("S1",)),
        [Source("S1", source_text, is_ocr=True)],
        Policy(ocr_quote_threshold=0.90),
    )
    assert result.status == "pass"
    assert result.match_method == "fuzzy"
    assert source_text[result.matched_start:result.matched_end] == result.matched_text
