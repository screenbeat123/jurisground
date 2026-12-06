# Changelog

## 0.3.1 (2026-12-06)

- Preserve Polish dot dates (`12.05.2026`), ISO dates (`2026-05-12`), version strings (`1.2.3`), and hyphenated numeric codes (such as NIPs and postal codes), and stop truncating digit-bearing tokens in `content_stems()`.
- Normalize Unicode decimal digits (`Nd`), NFKC signs (`－`, `＋`, etc.), and typographic thousands spaces (`\u2007`, `\u2008`, `\u2009`, `\u200a`) consistently across number extraction and boundary checks.
- Measure `min_quote_chars` and quote-expansion checks on normalized text, pass `Policy.min_quote_chars` into quote matching, filter absent OCR-typo words out of fuzzy anchor selection, and enable fuzzy matching for 1- and 2-word OCR quotes.
- Speed up `verify_batch` with an ASCII fast path in offset-preserving normalization, per-batch source and page caching, binary-search seed separation, candidate score memoization, and removal of the redundant fallback pass.
- Add `--max-bytes` to the CLI (default 25 MiB), reject duplicate `Source.id` entries, deduplicate `claim.source_ids`, validate `Policy` numeric bounds and `Source`/`Claim` sequence fields, and prevent below-threshold finding metrics from rounding up to the failed threshold.
- Keep Polish statutory citations intact before spaced prose dashes followed by short Polish words while still rejecting citation ranges.
- Resolve both previously tracked tokenizer limitations: decimal tokens no longer collide in lexical scoring (`00.001` vs `0.1`), and dingbat digits such as `➀` remain usable content tokens.

## 0.3.0 — 2026-09-22

- Compare claim and quote numbers with the matched source fragment, and expose `evidence_numbers` in results.
- Match whole numeric tokens so `100` cannot use part of `-100` or `1000` as evidence. Preserve signs and common grouped formats without guessing ambiguous separators such as `12,500`.
- Find the correct OCR fragment when a closer text match contains the wrong number.
- Match equivalent Unicode text while keeping offsets into the original source.
- Parse common Polish statutory citations and optionally bind them to source metadata. Reject unsupported ranges and malformed unit continuations without shortening them into another citation.
- Treat blank or unusable claims as `unverified`, and check lexical overlap for short claims too.
- Remove `Policy.min_content_stems_for_support` and require named arguments after the first three settings. Preserve the 0.2.0 `ClaimResult` constructor, with `findings` in position fifteen; new result fields require names.
- Report invalid CLI input without a traceback, accept UTF-8 BOM files, and preserve Unicode JSON output on Windows consoles.
- Include the synthetic demo and adversarial regression fixtures in source distributions.

## 0.2.0

- return the verified source fragment and character offsets for matched quotations;
- report whether a quote matched exactly, after normalization, or through fuzzy matching;
- keep span fields empty when a quote does not meet the verification threshold.

## 0.1.2

- remove two misleading Policy switches that did not have sound public semantics;
- treat an empty batch as `unverified` instead of `pass`;
- remove unused finding severity plumbing and the unused Polish legal adapter;
- trim synthetic regression cases to distinct behaviors and remove the duplicate benchmark/report path;
- replace artificial test wording with natural examples;
- clarify that the public repository was extracted from a longer-lived parent project.

## 0.1.1

- base lexical-support gating on normalized content stems instead of raw whitespace-separated words;
- expose the minimum content-stem count and expansion-support threshold through `Policy`;
- add regression coverage for stopword-heavy claims and configurable support thresholds.

## 0.1.0

- extracted a standalone deterministic grounding core from a larger legal-AI system;
- quote existence/fuzzy matching;
- numeric provenance checks;
- claim-to-quote and claim-to-source support scores;
- source-ID validation;
- fail-closed batch gate;
- CLI, synthetic adversarial regression suite, and GitHub Actions CI;
- optional Polish legal normalization adapter.
