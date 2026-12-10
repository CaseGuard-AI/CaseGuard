# Area-of-law review sample (#200)

`sample-v1.csv` holds 200 judgments for the hand review in `docs/engineering/case-taxonomy.md` §6. It's stratified by proceeding type and then bench, and contains full judgments only (`--full-text-only`).

It was made on 2026-11-29 from corpus `eval-frozen-2` (`dumps/2026-11-28-4`) with taxonomy v1:

```powershell
pnpm ai:classify-areas                                   # label every judgment (raw.area_label)
pnpm ai:classify-areas -- --sample 200 --full-text-only --seed 1 --out ../../eval/area-review/sample-v1.csv
```

## How to label it
Follow §6.1 step 2.
- Fill in `gold_area`, using an area id from `packages/contracts/taxonomy/case-taxonomy.v1.yaml`, or `unclassified` if the text can't tell you.
- Also fill in `gold_subcategory` if you know it, plus `reviewer` and `notes`.
- **Hide the `predicted_area`, `predicted_subcategory`, `confidence`, `reason` and `evidence` columns while you label**, so your labels stay blind.
- Split the rows between reviewers, and have a second reviewer check a few disagreements.
- Start the interactive helper from the repository root with:

  ```powershell
  uv run --project services/ai --with pyyaml python scripts/label_sample.py
  ```

  It reads matching `full_text` records from `services/collector/data/partitions/*/documents/*.jsonl` by `collector_id`. Use `--text-dir <folder>` to add `.txt` files whose names match a sample `document_id` or `collector_id`. If no local text is available, the helper prints a clickable link to the official judgment.
- Then commit the filled copy as `sample-v1-labelled.csv` and run:

```powershell
pnpm ai:classify-areas -- --score ../../eval/area-review/sample-v1-labelled.csv
```

## What the classifier gave on the whole corpus (2026-11-29)

| | Judgments |
|---|---:|
| All judgments | 56,649 |
| Head-note only, with no head-note (nothing to read) | 50,137 |
| Text, but no statute the rules know | 5,465 |
| Procedural law only (CrPC/CPC never decide an area) | 294 |
| No clear lead, or only weak evidence | 88 |
| **Labelled with an area** (clear lead 656, keyword tie-break 9) | **665** |

- The `unclassified` rate is **98.8%**. Among judgments with text it's about 90%.
- In the sample, 143 of the 200 rows are predicted `unclassified`.
- The review still matters. It tells us whether those 143 are *correctly* unclassified, and whether the 57 labelled ones are right.
- The 85% bar is about how many labels are correct. Coverage this low means that even if the labels pass the bar, area filters would only reach about 1% of the corpus. That's a decision for the team after scoring.
