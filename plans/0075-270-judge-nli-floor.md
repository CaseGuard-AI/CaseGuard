> **Status:** Done · **Issue:** [#270](https://github.com/CaseGuard-AI/CaseGuard/issues/270) · **PR:** [#273](https://github.com/CaseGuard-AI/CaseGuard/pull/273)

# #270: the LLM judge can't lift a near-zero-NLI citation

## Context
`FallbackSupportChecker.check` (`services/ai/src/caseguard_ai/trust/support.py`) returned the judge's verdict outright whenever NLI was `uncertain`. In the #192 NIM run, that turned three QSO citations with P(entailment) 0.005–0.09 (one to the wrong article) into `verified`. That breaks NFR-4 (no unflagged incorrect citation).

## Change
- `FallbackSupportChecker(..., llm_pass_floor=0.2)`. A judge `pass` with P(entailment) below the floor, or with no NLI score, gives `uncertain`. A judge `fail` and `uncertain` stand unchanged.
- Setting `SUPPORT_LLM_PASS_FLOOR` (config.py, .env.example), wired in `api/deps.py:get_support_checker`.
- `SupportResult.judge_verdict` is recorded as `checks.judge_verdict` (verify.py) and documented in ai.v1 `Verification.checks`. No migration: `checks` is JSON.
- `VERIFIER_VERSION` is now `m2-support-2`.

## Tests
`services/ai/tests/test_support.py`: the three #270 scores stay `uncertain` and `decide("pass", …)` gives `needs_review`; scores 0.2 and 0.35 pass; a judge fail is never softened; no score stays uncertain; the floor is configurable.

## Out of scope
- The art. 39 vs 38 retrieval miss.
- The 20% judge spot check, which comes with the eval harness.

## Verification
`uv run pytest`, `ruff check`, `ruff format --check`, mypy in services/ai. Optionally, re-ask the QSO question through the Colab tunnel.
