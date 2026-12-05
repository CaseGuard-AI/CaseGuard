> **Status:** Done · **Issue:** [#321](https://github.com/CaseGuard-AI/CaseGuard/issues/321), [#303](https://github.com/CaseGuard-AI/CaseGuard/issues/303) · **PR:** [#324](https://github.com/CaseGuard-AI/CaseGuard/pull/324)

# #321 / #303: theft scenarios and plain-language SRA s.42 rows

## Context
After plan 0087, #321 (`heldout-005`, PPC s.378, en) did not reproduce on dev-068..070, so harder rows were needed. #303 (roman_ur, SRA s.42) reproduced only on dev-067, a question with no "title" or "plaintiff" in it. Held-out phrasings were not read.

## Rows
- **dev-071..073 (civil, SRA s.42, en/ur/roman_ur):** the same questions in everyday words with no legal terms ("can the court just confirm the house is mine?", "can a court declare I am my father's heir?", "can my case fail if I only ask the court to say the land is mine?").
- **dev-074..076 (criminal, PPC s.378, en):** scenarios that never say "theft": a hidden bicycle, jewellery moved but caught inside the house, and a severed tree (Explanation 1).
- **dev-077/078:** unanswerable (Australia's Criminal Code Act 1995, the UK Senior Courts Act 1981). Without them dev would be 7.9% unanswerable, below the 8–12% range.
- `test_the_committed_splits_follow_prd_section_11` pinned exactly 10 unanswerable questions in total. That was missed when dev was allowed to grow (plan 0084). It now pins held-out at 4 and requires dev ≥ 6.
- `eval:testset check --corpus` is ok on Colab (dump 2026-11-28-4).

## Findings (Colab, k20+s20, 2026-12-02)
| Row | en | ur | roman_ur |
|---|---|---|---|
| dev-071 (plain: confirm ownership) | ❌ dense 28 | ✅ rr 1 | ✅ rr 2 |
| dev-072 (plain: heir) | ❌ not in either list | ❌ | ❌ |
| dev-073 (plain: proviso) | ❌ not in either list | ❌ | ❌ |
| dev-074..076 (theft scenarios) | ✅ rr 4, 1, 1 | – | – |

- **#321 does not reproduce on 6 dev rows.** The miss is either specific to the held-out wording or comes from generation (retrieval found the gold, but the answer cited nothing). The held-out run's per-row metrics for `heldout-005` can tell which, without reading the question.
- **#303 is a plain-language gap, not a translation one.** When a question uses none of the statute's words, the gold isn't retrieved in any language. The floors can't help, because the gold isn't in the top 50 of either list.

## Next
A query-rewrite step before retrieval (plain wording → statute vocabulary, or a hypothetical statute passage to embed), measured with `eval:sweep` on every answerable dev row in all three languages.
