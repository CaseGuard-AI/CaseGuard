> **Status:** Done · **Issue:** [#281](https://github.com/CaseGuard-AI/CaseGuard/issues/281) · **PR:** [#282](https://github.com/CaseGuard-AI/CaseGuard/pull/282)

# #281: the Urdu / Roman-Urdu Q&A flow (PRD §8.3, FR-LANG-1)

## Context
PRD §8.3 sets out the flow for Urdu and Roman-Urdu questions: detect the language, translate to English and keep both versions, run sparse search on the English and dense search on the original, answer in the user's language with quotes kept verbatim (FR-RES-10), and run the trust layer on English claim text. FR-LANG-1 is met when the Urdu rows of the test set cite the same sections as their English rows. Before this change, `Question.language` only chose the answer language (`q.language or "en"`). Nothing was detected or translated, and the trust layer checked whatever language the claim was written in.

## Change
- **Detection.** `research/language.py`: `detect(text) -> "en" | "ur" | "roman_ur"`.
  - Urdu script: at least half of the letters are in the Arabic Unicode blocks.
  - Roman Urdu: at least 2 words, and at least 25% of the words, come from a curated list of Roman-Urdu function words and legal words (`hai`, `kya`, `ki`, `mein`, `nahi`, `saza`, `zamanat` ...). The list leaves out words English legal questions also use (`is`, `to`, `me`, `par`, `main`, `se`, `bad`, `mere`, `kin`, `wali`) and the terms of art Pakistani lawyers write in English (`qatl-i-amd`, `qisas`, `Qanun-e-Shahadat`).
  - A language the caller sets always wins for the answer language.
- **Translation.** `research/prompts/translate_v1.py` (`translate-v1`) goes through `ModelGateway.chat` with the `generation` role, the request's allow-list and its override. It keeps statute names and section numbers. Whether to translate depends on the question's own text (detected `ur` or `roman_ur`), not on the caller's language: a caller who sets Urdu but types English needs no translation. An empty reply falls back to the original question. B0 retrieves nothing, so it never translates.
- **Trace.** For a translated question, `models` gains `question_language`, `translate_prompt`, `translation_model`, `question_original` and `question_en`, plus `language` for any non-English answer. No migration. English traces are unchanged.
- **Retrieval.** `retrieve(..., dense_question=None)`. When it is set, the dense search embeds it (the original question) and the sparse search and cross-encoder read `question` (the English). Without it, behaviour is exactly as before. `mode` and `rerank` are unchanged.
- **Answer prompt v2.** `research/prompts/answer_v2.py` (`answer-v2`) is used only when the answer language is `ur` or `roman_ur`. English stays on `answer-v1`. v2 asks for:
  - the answer in the user's language, with terms of art in English in brackets;
  - QUOTES copied verbatim and never translated;
  - an `ENGLISH CLAIMS:` section of `[p:N] <English sentence>` lines. The issue's "[S#]" is this codebase's `[[p:N]]` marker. The English question goes to the model next to the original.
- **Parser.** `parse_reply` reads the optional `ENGLISH CLAIMS` section. Its lines go to the markers of passage N in order. A line may start with several `[p:N]`. `Marker.gloss` (default `None`) and `Reply.glosses` are new. A reply without the section parses as before.
- **Trust layer.** `verify_markers(..., answer_language=None)` and `verify_citation(..., support_claim=None, claim_language=None)`. For a `ur`/`roman_ur` answer, the support check reads the marker's English gloss when there is one, otherwise the user-language claim (the NLI model is multilingual). Each citation records `checks.claim_language` (`en` or the answer language) and `checks.claim_en` (the gloss that was read). The stored and displayed claim stays in the user's language. English and drafting calls record nothing new.
- **Eval.** `eval/run.py`:
  - `--language ur|roman_ur` runs only the rows with that phrasing, asked in that language. The run file is `...-<baseline>-<language>.json` and records `config.language`, the answer-v2 and translate-v1 prompts, and each question's `translation`.
  - `compare-lang <english> <urdu>` reports per row whether the cited `{act, section}` sets match, ending with `matched M/N`.
  - `compare` gains a `lang` column.
  - Documented in `eval/README.md`.
- **Contracts and web.** No change. `language` is already optional in `AnswerRequest` ("Omit to auto-detect"), the `Language` enum already has all three values, and `Verification.checks` is an open object.

## Tests
`services/ai/tests/test_urdu.py`:
- detection: every test-set phrasing (100 English, 15 Urdu, 15 Roman Urdu: 130/130), plus English legal questions with Latin terms.
- the translate step runs only for Urdu or Roman-Urdu text, and both versions are kept in `models`. The caller's language wins for the answer. An empty translation falls back.
- the dense/sparse/rerank query split, and no change without `dense_question`.
- answer-v2 parsing with and without glosses, and v1 replies read as before.
- `verify_markers` uses the gloss, falls back to the user-language claim, and records `claim_language`. English records nothing new.
- the eval `--language` option, its file name and config, and `compare-lang`.
- the route end to end with `AI_TEST_DATABASE_URL`.

The existing tests pass unmodified.

## Out of scope
- `UNANSWERABLE_TEXT` is still English for Urdu answers.
- The translation is not cached.
- `checks.claim_language` / `claim_en` aren't described in the contract, because the object is open.
- No measured FR-LANG-1 run on `eval-frozen-2` yet.
- The test set's Urdu phrasings still need native review (#105).

## Verification
In `services/ai`: `uv run pytest`, `ruff check`, `ruff format --check` and `mypy src`. Then `pnpm eval:run -- --baseline B2 --language roman_ur --limit 2` and `compare-lang` against the English run.
