# Urdu review (#105)

Every Urdu string in the app was machine-assisted. Before the M3 "Urdu UI" ships, a native speaker has to review it (FR-I18N-2, FR-LANG-2). This folder holds the sheet for that review.

## For the reviewer

Open `ur-review.csv` in Google Sheets (File → Import) or Excel (Data → From Text/CSV, UTF-8). It has one row per string:

| Column | What it is |
|---|---|
| `priority` | **1**: legal and trust wording (trust flags, the procedural linter, research answers). **2**: the working screens (cases, documents, drafting, precedents). **3**: navigation, account settings and errors. Start with 1. |
| `key` | Where the string is used. Leave it as it is. |
| `english` | The source text. |
| `urdu_current` | What the app shows now. |
| `urdu_corrected` | **Fill this in only if `urdu_current` is wrong or awkward.** Leave it empty when the current text is fine. |
| `notes` | Anything to keep, such as `{count}`, and your comments. |

Please:
- Keep every `{name}` exactly as it is, in Latin letters. You can move it within the sentence. In `{count, plural, one {...} other {...}}`, translate only the text inside the inner braces.
- Use the standard Pakistani legal terms, for example ضمانت (bail), عرضیِ دعویٰ (plaint) and دفعہ (section). If an English term of art is clearer for a lawyer, write it in brackets after the Urdu.
- The trust flags (verified, needs review, not supported...) appear on every answer. Make sure they read as cautious and clear, not alarming.
- Add a note in `notes` for anything you aren't sure about.
- The two `services/ai:` rows are the note shown above an answer to a "law as of" question, in Urdu and Roman Urdu.

Send the filled sheet back as CSV (UTF-8).

## For the developer

```bash
node scripts/urdu-review.mjs export   # regenerate the sheet from en.json / ur.json
node scripts/urdu-review.mjs apply    # copy filled urdu_corrected cells into ur.json
```

- `apply` changes only the keys whose `urdu_corrected` cell is filled. It refuses the whole sheet if a row's `{placeholders}` differ from the English, or if a key isn't in `ur.json`.
- Fix the `services/ai:` rows by hand in `services/ai/src/caseguard_ai/research/answer.py` (`AS_OF_NOTES`).
- Then run `pnpm --filter web test`, `lint`, `typecheck` and `build`, check the screens in Urdu (RTL), and open one PR that closes #105.
