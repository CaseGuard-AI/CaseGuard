# Curating section histories (temporal option (b))

**Owner:** services/ai · **Issue:** #275 · **Spec:** PRD §10, FR-TEMP-1..6, FR-GRAPH-2

This page explains how to record the amendment history of a statute section so CaseGuard can answer "what did s. X say on date D?" (FR-TEMP-5). The machinery is in `services/ai/src/caseguard_ai/temporal/`. Nothing here is law. **No real history goes in until someone has checked it against the amending act texts** (PRD §10.2).

**Where to start:** [`temporal-worksheet.md`](temporal-worksheet.md) lists 11 candidate sections with their current text and the amendment footnotes the Pakistan Code PDFs print for them (#268). They are leads to check, not facts.

## What gets stored

| Table | One row per | Key fields |
|---|---|---|
| `corpus.amendment_events` | change an amending act made to one section | `change_type` (amend, substitute, insert, omit, repeal), `commencement_date`, `source_url`, `needs_confirmation`, `human_confirmed`, `verification_status`, `last_verified_on` |
| `corpus.section_versions` | version of a curated section | full `text`, `valid_from`, `valid_to`, `recorded_at`, `is_current`, `introduced_by`, `verification_status`, `last_verified_on`, `source_url` |

- Periods are **half-open**: `[valid_from, valid_to)`. `valid_to` is the day the next version, or the repeal, took effect. It is NULL while the version is in force.
- `is_current` is true exactly when `valid_to` is NULL, and a section has at most one current version. A repealed section has none.
- Superseded versions are **never deleted** (FR-TEMP-1). The loader refuses a file that leaves out a version already recorded, and a database trigger refuses `DELETE`.
- `recorded_at` is when CaseGuard first stored the version. It does not change on a reload.
- `section_id` uses the same ids as `corpus.chunks.section_id`: `497`, `24A`, `O.XXI.r.60`.

## The file format

Use one YAML file per act, in `services/ai/temporal/<act>.yaml`. The complete worked example is `services/ai/tests/fixtures/temporal/fake_act.yaml`. That act is invented, so use it for the shape only.

```yaml
act: CrPC                       # the code used everywhere else (graph labels, eval gold)
title: <exact corpus.documents title of the principal act>
source_url: <Pakistan Code URL of the principal act>
curated_by: <your name>
verification_status: needs_review   # the default for every record; verified needs last_verified_on
last_verified_on: 2026-12-01
sections:
  "497":                        # quote ids so YAML keeps them as text
    heading: <heading>
    versions:                   # oldest first
      - valid_from: <date the principal act's text took effect>
        text: |
          <full text of that version>
      - valid_from: <commencement of the amendment>
        introduced_by: <event id>
        text: |
          <full text after the amendment>
  "154": {}                     # events only, no versions: shown as "current text only"
events:
  - id: crpc-<year>-s497        # stable, lower-case, unique in the file; never reuse one
    section: "497"
    change: substitute          # amend | substitute | insert | omit | repeal
    amending_act: <exact title of the amending act>
    commencement: <YYYY-MM-DD>  # leave out only with needs_confirmation: true
    source_url: <URL of the amending act>
    human_confirmed: true       # once a second person has checked it
```

The loader checks:

- Versions are listed oldest first, with distinct `valid_from` dates and no overlaps. An explicit `valid_to` that leaves a gap, or closes the last version, needs a `repeal` or `omit` event for that section commencing on that day.
- Every `introduced_by` names an event in the file for the same section, and the event's commencement equals the version's `valid_from`.
- Every event names a section listed under `sections`, has a `source_url`, and has a commencement date. Without one it must have `needs_confirmation: true`.
- A dated event on a curated section falls on a version boundary. An amend, substitute or insert commences on some version's `valid_from`. A repeal or omit commences on the `valid_to` of the closed last version, or at a gap. Otherwise `as_of` would serve text the event had already changed as if it were current. There are two exceptions: events dated before the earliest recorded version (outside coverage), and events still flagged `needs_confirmation`.
- Unknown keys, bad dates (including a date written with a time) and unknown statuses are errors. A file that is not UTF-8 is also an error. All problems are reported at once, and nothing loads until the file is clean.

## Commands

```sh
pnpm temporal:load -- --check temporal/crpc.yaml   # validate only (paths are relative to services/ai)
pnpm temporal:load                                 # load every services/ai/temporal/*.yaml
pnpm ai:graph-build                                # adds the AMENDS/SUBSTITUTES/... edges
pnpm temporal:as-of -- CrPC 497 2015-06-01         # what was in force that day
```

Loading is idempotent, so an unchanged file changes nothing. These tables are **not in the corpus dump**, because the YAML in git is the source. Run `pnpm temporal:load` and `pnpm ai:graph-build` again after `pnpm data:pull --dump`.

## What `as_of` answers (FR-TEMP-6)

| Status | When | Text returned? |
|---|---|---|
| `in_force` | a version covers the date | yes, with its period, whether it is current, and the amendments between the date and today |
| `before_coverage` | the date is before the earliest recorded version | no |
| `not_in_force` | the date falls after a repeal or omission | no |
| `not_curated` | no versions for the section | no ("current text only; historical versions not recorded") |

It never labels the current text as historical.

## How to curate a real section

1. Start from the principal act as first enacted, then take each amending act listed for the section on Pakistan Code. The footnotes in the consolidated PDF ("Subs. by Ord. ...") are only leads. Do not rely on them as the source.
2. For every amending act, **read the amending act's own text**. Note exactly what it did to this section (amend, substitute, insert, omit, repeal), the commencement date, and its URL. The commencement can differ from the date of assent or publication. If it comes from a separate notification, record that too, in `notes`.
3. Rebuild the full text of each version by applying the changes in order. Each version must be the complete section, not a diff.
4. If anything is uncertain (a missing commencement, an ambiguous instruction, an Ordinance that lapsed), set `needs_confirmation: true` and explain in `notes`. Do not guess.
5. Have a second team member check the history against the same amending act texts. Only then set `human_confirmed: true`, `verification_status: verified` and `last_verified_on`.
6. Run `--check`, load, and run `as-of` for a date just before and just after each amendment (the FR-TEMP-5 acceptance test). Add those dates to the eval set's `as_of` questions.

The PRD candidates (PPC s.489-F and s.376, CrPC s.497 and s.154, CPC s.12 and O.VII, and Limitation Act articles) are **candidates only**. The list is final once each history has passed step 5.

## Correcting a mistake

- **Wrong text, status or dates other than `valid_from`:** fix the file and reload. The row is updated in place and `updated_at` moves.
- **Wrong `valid_from`:** this is the version's identity, so the loader will not drop the old row. Removing it is a deliberate database operation: the table owner disables the `section_versions_no_delete` trigger, deletes the row and enables the trigger again. Record why in the PR.
- **A wrong event:** delete it from the file and reload. Events are removed when they leave the file, and the next graph build drops their edges.

## Not covered yet

- Record-time snapshots from collector re-runs (PRD §10.3).
- Real statute histories: none is loaded yet, so every real section is "current text only" until one is curated and checked (#268).
