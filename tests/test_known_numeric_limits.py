from jurisground import Claim, Policy, Source, verify_claim


def test_decimal_fragments_are_not_equivalent_numbers():
    quote = "The value was 0.1."
    result = verify_claim(
        Claim("C1", "00.001", quote, ("S1",)), [Source("S1", quote)],
        Policy(require_numbers_in_quote=False, require_numbers_in_source=False),
    )
    assert result.status == "fail"


def test_identical_dingbat_digit_is_usable_content():
    quote = "The recorded value was ➀."
    result = verify_claim(Claim("C1", "➀", quote, ("S1",)), [Source("S1", quote)])
    assert result.status == "pass"
