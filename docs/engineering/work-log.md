# Work log

Important work on the handoff ([`handoff.md`](handoff.md)), newest last. Each entry is short: what was done and why it matters. The detail lives in the linked plan, PR and issue. Where things stand now: [`session-handoff.md`](session-handoff.md).

## 2026-11-10

### The plan for the whole handoff
Read `handoff.md` and wrote the implementation plan, [`handoff-plan.md`](handoff-plan.md): what to build, in what order, and what only a person can do. Choices agreed:
- embeddings and the reranker run in-process;
- the AI model provider is switchable (local Ollama, free cloud tiers, NVIDIA NIM);
- manual items are a checklist, so no code waits on them.

### Refresh rate limit (#83, PRs #157, #158)
`POST /auth/refresh` got its own limit, 120 per IP per 15 minutes, separate from sign-up and password reset. Page reloads from one shared network no longer lock people out. The contract declares the 429 response (#157 is the contract, #158 the code). Plan: `plans/0028`.

### Collector works on the live sites again (#147, PR #159)
The collector had been storing nothing from Pakistan Code or SHC. Fixed:
- Pakistan Code's broken certificate chain, by bundling the missing intermediate certificate (TLS checks stay on);
- relative links on both sites, `<base href>` and `../pdffiles/`;
- SHC's new download links;
- empty and non-PDF downloads, which are now flagged instead of saved.

SHC records also say explicitly when they're only a head-note. A live `--limit 5` run stored statutes and judgments with full text. Plan: `plans/0029`.

### Database schemas for services/ai (#15, PR #160)
Alembic migrations for:
- the `corpus` schema: documents, chunks with bge-m3 vectors and a full-text index, and the corpus settings record;
- the `ai` schema: answer traces, citations, the single trust store for citation statuses, and users' case chunks.

The AI image migrates on start, and CI tests the migrations. Existing Docker volumes need `pnpm db:rebootstrap` once. Plan: `plans/0030`.

### Model gateway (#21, PR #162)
One way to call any OpenAI-compatible AI provider (NVIDIA NIM, Gemini, Groq, OpenRouter, OpenAI, Anthropic, Ollama), with local Ollama as the fallback. Only providers the Admin has allowed are ever used; if none fits, the answer is 503. ADR-0008 records that embeddings and the reranker run in-process. Plan: `plans/0031`.

### Corpus loader (#16, PR #163)
`pnpm data:load` puts the collector's records into `corpus.documents`:
- re-runs are safe, and duplicate text is stored once;
- provenance and the head-note and third-party labels are kept;
- a head-note row can never replace a full judgment;
- records with no usable text or no source link are skipped and counted.

Plan: `plans/0032`.

### Case taxonomy proposal for the supervisor (PR #161, issue #164)
[`case-taxonomy.md`](case-taxonomy.md) proposes labelling every judgment with an area of law and sub-category, plus a proceeding type; civil or criminal follows from those two. The numbers come from 18,027 real SHC judgments: all 57 case-type codes are mapped, and 7 questions are set out for the supervisor.

### Merged the first seven handoff PRs into `staging`
Merged #157, #158, #159, #161, #162, #160 and #163, in that order. Conflicts were resolved by keeping both sides, and each merge was locked to the commit CI had tested. One auto-merge silently duplicated code; it was caught and fixed before merging. Every suite passed on `staging` afterwards, and `main` was not touched. Closed #83, #147, #15, #21 and #16.

### Collector partitions (#153, PR #165)
`--partition <name>` crawls one bounded slice of the corpus into its own folder, ready to share later (#152):
- `pk-code-seed`: the 7 seed statutes and the Constitution, by title;
- `shc-meta`: the metadata of every SHC judgment, no PDFs;
- `shc-criminal` / `shc-civil`: PDFs for a chosen selection only.

Unselected items are never downloaded, and discovery stops once everything selected has been found. Each run records the partition, the selection file's checksum and the source snapshot. [`PARTITIONS.md`](../../services/collector/PARTITIONS.md) is the registry. Plan: `plans/0033`.

### SHC case-type map and selection generator (#153, PR #165)
- `selections/matter_type_map.csv` maps all 57 SHC case types from the taxonomy to a proceeding type and to civil, criminal or "either".
- `tools/make_selection.py` draws a balanced, repeatable sample for one branch, by case type and year. It leaves out constitutional petitions, judgments without a file and, with `--exclude`, chosen proceeding types.

### Chunking and bge-m3 embeddings (#18, PR #167)
`pnpm data:embed` turns loaded documents into searchable chunks:
- statutes by section, with locators like "s. 302", "Art. 199" and "O. XXI r. 60" (chunks never cross a section);
- judgments in paragraph windows of about 500 tokens;
- head-note-only records as one flagged chunk.

The chunks are embedded with BAAI/bge-m3 in-process, pinned to a model revision, and the full-text index fills automatically.
- **Safe to re-run:** stop it any time; it redoes only what changed, and it refuses to mix two embedding models.
- **Tuned on the live text** of the CPC, CrPC and Contract Act: it finds every section that hasn't been repealed.

Plan: `plans/0034`.

### Loader fix: one judgment in two partitions (PR #166)
Loading `shc-meta` together with `shc-civil` or `shc-criminal` crashed, because both hold each selected judgment under the same id. It was found by running #153 and #18 on live data. The loader now keeps one record per id, and the full judgment always wins over its head-note row.

### Hybrid retrieval (#19, PR #168)
Search over the corpus, in four steps:
1. a meaning-based search (bge-m3 vectors) and a keyword search (Postgres full text), top 50 each;
2. the two lists merged with RRF (k = 60);
3. the top 20 re-scored by the bge-reranker cross-encoder;
4. the best 8 returned, each with its section, title and official link.

A user's private case files are searched only for their own allowed cases. The rule is enforced inside the database queries, and a test with hidden "marker" documents proves other users' files never come back (FR-CASE-6, release-blocking). Every ranked list is kept for the answer trace. Plan: `plans/0035`.

### The first real crawls, and what they changed
Run on one laptop with the partitions:
- **`pk-code-seed`:** stored all 7 seed statutes with full text. It also showed two pattern mistakes, both fixed in #165:
  - an unanchored "Limitation Act" pulled in two unrelated Acts;
  - the Constitution was missed, because the site's title has a double space.

  Pakistan Code lists no separate amendment acts: each statute's text is the consolidated version.
- **`shc-meta`:** 56,649 judgments in about 10 minutes: 9,491 civil, 19,090 criminal, 27,947 constitutional petitions, and 121 with 10 case-type codes not in the map yet.
- **Selections:** a proportional civil sample was 42% tax references. `--exclude` was added, and with tax, company, special-law appeals and succession left out, 4,684 civil judgments remain (taxonomy decision 3). 3,000 criminal and 3,000 civil judgments were selected.
- **First PDF batches:** criminal 300 stored (231 with full text); civil 333 stored (244 with full text). 22 scans need OCR, about 10% of downloads weren't PDFs, and 24 downloads failed while the SHC site was down.

### Retry failed PDF downloads (PR #169)
Judgments whose PDF download failed because the court site was down (HTTP 521/525) are now retried on the next run, and the full judgment replaces the head-note row. Permanent problems (scans, non-PDF files) aren't retried. `--requeue-failed-downloads` marks failures stored before this fix for retry. Plan: `plans/0036`.

### Answer route (#20, PR #170)
`POST /ai/v1/research/answer`, step by step:
1. find passages;
2. ask the AI model to answer, citing them with exact quotes;
3. check every citation: the passage was found, the document exists, and the quote is word for word;
4. store the answer with its statuses.

In M1 a citation is at best "needs review", never "verified", because the support check comes later. Questions the corpus can't answer return "not answerable". It also adds the citation and source lookups the web app calls. 175 AI tests pass. Plan: `plans/0037`.

### Merged the second and third rounds into `staging`
- **Second round:** #165, #166, #167 and #168, in that order. #167 and #168 needed their CHANGELOG, handoff and README conflicts resolved by keeping both sides, and each resolved branch was checked to differ from `staging` only by its own files. Closed #153, #18 and #19.
- **Third round:** #169 and #170. The review of #170 checked:
  - the existence check: verbatim quotes, only line breaks forgiven, short quotes rejected;
  - that nothing is ever "verified" in M1;
  - that the question is never logged or stored;
  - that every new route needs the service token.

  Closed #20.

All CI was green, all branches were kept, and `main` was untouched.

### Closed #148: SHC has enough civil judgments
The ≤2% worry came from the small "reported only" listings. The full catalogue has 9,491 civil judgments, all with files, so the PRD's 3–5k civil target can be met. The labelling question stays with the supervisor (#164).

### Session handoff on GitHub (PR #171)
[`session-handoff.md`](session-handoff.md), this log and [`handoff-plan.md`](handoff-plan.md) were added to the repo, so a teammate can pull `staging` and continue. The crawled data itself isn't shared until the Hugging Face repo exists (#151). Until then, the handoff gives the commands to rebuild it.

### Forward-only session handoff, with the Hugging Face steps
[`session-handoff.md`](session-handoff.md) now covers only what comes next. Done work lives in this log. New in it:
- the `caseguard` Hugging Face org: setup, what to upload and how (fast options for `shc-meta`), and downloading;
- a small corpus (the 8 laws, about 15 minutes) for the demo, so nobody has to wait for the 8-hour full embedding;
- who does what while the embedding runs.

### Corpus dumps: `data:dump` and `data:pull --dump` (#154)
The embedded corpus can now be shared, so teammates restore it instead of embedding for 8 hours:
- `pnpm data:dump` checks the embed run finished, writes `corpus.dump` and `manifest.json`, and publishes them to a new `dumps/<date>[-N]/` on Hugging Face. It never overwrites, and it moves `LATEST` and tags the dump (`--freeze` for evaluation dumps).
- `pnpm data:pull -- --dump latest` checks the checksum and the migration revision, shows what you have, asks, and replaces only `corpus`.

It uses `COPY` through psycopg, not `pg_dump`, so it needs no matching Postgres client on Windows or in CI. Plan: `plans/0038`.

### "Law as of" date (#96, PR #181)
A question can now be asked about the law on a past date. The date was already accepted and audited, but nothing used it. Now:
- the search leaves out judgments decided after the date, inside the database queries. Judgments with an unknown date stay in;
- statutes stay as they are, because no historical versions are curated yet. The answer says so in a note, in its own language;
- the note is stored with the message and shown under the answer.

The new column is migration **0009**. Number 0008 is kept for the roles migration. Plan: `plans/0040`.

## 2026-11-12

### Lawyer, Researcher and Administrator roles (FR-AUTH-2)
The app had only `user` and `admin`; the PRD names three roles. Now:
- migration `0008_user_roles` turns every `user` into a `lawyer` and allows `lawyer`, `researcher` and `admin`;
- sign-up asks "Lawyer or Researcher" (Lawyer by default). Asking for `admin`, or any other role, is a 400, so admins still come only from `pnpm db:create-admin`;
- the admin console shows each user's role, and admin routes stay 403 for Lawyers and Researchers.

Old access tokens that say `user` are refused, and the web's refresh replaces them. The Urdu role names and sign-up strings need a native speaker's review (A11).

### Stale flag on old sources (FR-TRUST-6)
A citation now carries the `stale` chip when its corpus source was last retrieved more than 180 days ago, or has no retrieval date at all. The window is `TRUST_STALE_DAYS` (TBD-13). The flag doesn't change the status, and users' own case files are never flagged. The web app and the contracts already had the flag and its labels, so only services/ai changed.

### The citation support check (FR-TRUST-3, FR-TRUST-9)
Citations can now be **verified**. After the existence check passes, the claim is tested against the stored quote:
- by a multilingual NLI model, `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`, pinned to `b5113eb3…` and run in-process (ADR-0008 addendum). P(entailment) ≥ 0.7 passes, P(contradiction) ≥ 0.7 fails, anything else is uncertain;
- only when NLI is uncertain, by the LLM judge (prompt `support-v1`), and only if the request's allow-list reaches a judge provider. A judge error stays uncertain.

A failed existence never runs the support check, so no model can rescue it. The verifier version is `m2-support-1`. Tests use a stub checker, so CI downloads nothing.

`pnpm ai:support-eval` scores 46 hand-labelled pairs (PPC, CrPC, CPC, Contract Act, Constitution). First run, NLI alone, CPU:

| | precision | recall | n |
|---|---|---|---|
| pass | 1.000 | 0.667 | 21 |
| uncertain | 0.435 | 0.833 | 12 |
| fail | 0.778 | 0.538 | 13 |

Accuracy is 0.674. Nothing unsupported passed, so no citation was wrongly verified. The misses fall into uncertain, so those citations go to review (and to the judge, when one is allowed). The 0.7 thresholds are still TBD-13 defaults until calibrated on the development set.

### ADR-0009: user API keys (#92)
Decided how a user's own model key reaches services/ai (FR-SET-2), choosing option (a) from the roadmap:
- apps/api alone stores keys, encrypted with AES-256-GCM under `KEY_ENCRYPTION_KEY`;
- it sends the decrypted key with each request over the internal network, and services/ai never stores or logs it;
- keys work only for cloud providers the Admin has enabled, and the API shows only the last four characters.

Key rotation is left for later. Plan for all of FR-SET-2 (ADR, contracts, api, services/ai, web): `plans/0041`.

### Contracts for user API keys and model choice (#93)
The contract the api, services/ai and web work codes against, stacked on the ADR:
- api.v1: list, save and delete your own keys (`/me/keys`, only the last four characters come back), `GET /models` for the enabled providers and their models, and `defaultModel` in settings;
- ai.v1: an optional `credential` on `AnswerRequest`, refused unless the provider is allowed and is a cloud provider, used for the generation role only.

`defaultModel` is now required in the settings response, so the api's settings contract tests fail until the api change (#94) returns it. Plan: `plans/0041`.

### API: user keys, model list and default model (#94)
apps/api now does its half of ADR-0009, stacked on the contracts (#93):
- `app.user_api_keys` (migration `0010_user_api_keys`) holds each key as AES-256-GCM ciphertext with a fresh IV, bound to the user and provider, plus `last4` for display;
- `/me/keys` saves, lists and deletes keys (403 for a disabled, unknown or local provider; 503 when `KEY_ENCRYPTION_KEY` is unset), and `GET /models` lists the enabled providers with a static model catalogue and `hasKey`;
- `/me/settings` reads and writes `defaultModel` (403 for a provider that isn't enabled, 400 for a model it doesn't offer);
- a question carries `credential` only when that provider is allowed, is a cloud provider and has a saved key, and the audit row gets the provider and model, never the key;
- the logger redacts `apiKey` and `credential.apiKey`, and a log-capture test checks a test key never reaches the output.

Migration numbers 0008 and 0009 are reserved for the roles and law-as-of branches, so this one is 0010 (journal `idx` 10; the runner orders by the journal's `when`, not `idx`). `.env.example` now leaves `KEY_ENCRYPTION_KEY` empty: a local `.env` with the old placeholder must be blanked or given a generated key. Plan: `plans/0041`.

### services/ai: a user's own key per request (FR-SET-2, step 2d of #92)
services/ai now accepts `credential` on the answer route, stacked on the contracts:
- it is refused with 400 before any model call unless the provider is in `allowedProviders` and has a cloud preset (`PRESET_BASE_URLS`, whose hosts match the ones the gateway already infers); `ollama` never takes one;
- otherwise it is the generation role's provider for this request only, and the gateway checks the allow-list again; the judge role keeps the env configuration;
- the key is a `SecretStr` on the way in and `repr=False` in `ProviderConfig`, so it shows up in no log, error or trace. Tests capture structlog and stdlib logs on a good answer, HTTP 500 and 401, and a timeout, and look for the key.

The route tests for this run without a database (`tests/test_credential.py`). Plan: `plans/0041`.

### Models & keys in Settings (#95)
A new section on the settings page, after Theme, built against the frozen contract:
- each enabled cloud provider shows `••••last4` and the date of a saved key, a password field to save or replace it, and Delete behind a confirmation; local providers say no key is needed;
- the typed key is cleared once saved, and the save mutation is reset and not cached, so the key is not kept in the page after the request;
- a default-model select grouped by provider (cloud providers only, since a default model is used only with the user's own key), with "Deployment default" for `null` and a hint when the chosen provider has no key yet;
- friendly errors for 403 (provider off or local), 503 (the server can't store keys), 400 and network failures.

The new Urdu strings under `Settings.models` need a native review (#105). It needs the api (#94) for a live demo.

### Research history sidebar (FR-RES-8, #86)
The Research Hub now lists past conversations, so a user can get back to an earlier thread:
- newest first, with a relative date, and the open one marked;
- a column on desktop and a drawer on phones, mirrored for Urdu;
- "New question", "Load more", and empty, loading and error states;
- a new question shows at the top straight away, without a reload.

It uses the existing `GET /conversations`, so only `apps/web` changed. "Save to case" waits for Cases. The new Urdu strings need native review (#105). Plan: `plans/0039`.

## 2026-11-16

### `pnpm research:ask`, the answer path from the terminal (#191)
A CLI that runs the Research Hub answer path end to end, without the web and api in between:
- it calls `answer_question` with the same dependencies as `/ai/v1/research/answer`, so what it prints is what the route would return;
- it shows what the route hides: the provider and model, latency, finish reason, token usage, and the raw model reply, so format problems are visible;
- `--providers` is the api's allow-list, `--json` is for scripts, `--show-prompt` prints the numbered passages; log lines go to stderr.

Found on the way: the NIM preset `nvidia/nemotron-3-super-120b-a12b` is end-of-life (HTTP 410), so `.env.example` and the README move to `nvidia/nemotron-3.5-super-vl-120b-a12b`. The measurement itself is #192: the demo corpus is placeholders, and embedding the real seed laws needs a machine with more memory than the development laptop. Plan: `plans/0042`.

## 2026-11-18

### Documents contract and the ingestion handoff (#100)
The contracts for uploads (roadmap A8), so the API (#101), the web (#102) and the ingestion workers (Stream C) can be built in parallel:
- api.v1: upload to a case (multipart, PDF/DOCX/PNG/JPEG/TIFF by content sniffing, 25 MB), list with a `caseId` filter, get, download through the API, delete (purged by a retried job) and retry. Statuses `queued / processing / done / flagged / failed`, and `flags` that name the stage and page, so a flagged document is never shown as clean;
- ai.v1: apps/api submits each attempt (`POST …/ingestion`, 202, idempotent per attempt) and polls it (`GET …/ingestion`); services/ai never calls apps/api, and apps/api decides on retries from `retryable`. ADR-0010 records why: no callback endpoint, one writer per schema, and a crashed job can just run again;
- `DocumentFlag` and `DocumentMediaType` live in ai.v1 and api.v1 `$ref`s them, like `Language`.

Only contracts, generated types and docs changed. Plan: `plans/0046`.

### Cases in the web app (FR-CASE-1, FR-CASE-4, FR-CASE-5, #99)
`/cases` is no longer a placeholder. A user can now keep each matter as a case and its research with it:
- a list of active cases, with archived ones on their own tab, showing the case number, court, next hearing and when it was last updated;
- a form for a new case and for editing one, with the fields of Table 4.29; parties and relevant laws are lists, and the limits match the API's, so most mistakes show before anything is sent;
- a case dashboard with the details, the research saved to the case, Edit, Archive (after a confirmation) and Unarchive, and "Ask in this case"; Documents, Drafts and Precedents say when they arrive;
- in the Research Hub, a question asked from a case starts its conversation in that case, and an open conversation can be saved to a case or taken out of one.

Only `apps/web` changed. The new Urdu strings under `Cases` need native review (#105). Plan: `plans/0045`.

### Dashboard: recent research and cases (FR-DASH-1, #104)
`/` is no longer the shell placeholder. It now has:
- a "Start research" card that opens the Research Hub;
- the five most recent conversations, with a relative date, each opening its thread;
- the five most recently updated active cases, with case number, court and next hearing, each opening the case;
- loading, empty and error-with-retry states for each list on its own.

The trust-badge and API-status demo left the page. Drafts join once they have a contract. The recent-cases query sits under the cases module's query key (#99), so any case change refreshes it. The new Urdu strings need native review (#105). Plan: `plans/0047`.

### Case taxonomy v1 approved (#164)
The supervisor approved [`case-taxonomy.md`](case-taxonomy.md) on 2026-11-18 and accepted all six recommendations in §9. The four `(confirm)` SHC codes are still open. The vocabulary is now [`packages/contracts/taxonomy/case-taxonomy.v1.yaml`](../../packages/contracts/taxonomy/case-taxonomy.v1.yaml), and a services/ai test checks it against the collector's `matter_type_map.csv`. Sub-categories can grow inside an area. A new area or proceeding type means a v2. The classifier and the 200-judgment review moved to #200. Plan: `plans/0048`.

### Hugging Face storage set up (#151)
The `caseguard` org and the private dataset `caseguard/corpus` exist, and members have write access with their own tokens. `.env.example` already had `HF_TOKEN=` and `HF_CORPUS_REPO=caseguard/corpus`. The storage spec and the handoffs now name the real repo instead of `<org>/corpus`. #152 (snapshot push/pull/status) is unblocked.

### Notifications contract (#103)
The contract for roadmap A9, so the API and the web bell can be built while the document jobs (#101) land:
- `GET /notifications` lists the caller's notifications newest first, optionally only the unread ones, and always returns the unread total, so the bell shows a dot only when there is something to read;
- `POST /notifications/{id}/read` and `POST /notifications/read-all` mark them read;
- a notification says what happened to which document (`document_done`, `document_flagged`, `document_failed`) and carries no display text, so the web words it in English or Urdu.

Only contracts, generated types and docs changed. Plan: `plans/0051`.

## 2026-11-19

### Documents page and case uploads (FR-DOC-1, FR-DOC-3, FR-DOC-4, #102)
`/documents` and the case dashboard's Documents card are no longer placeholders:
- on a case, a file can be dropped or picked; the type (PDF, DOCX, PNG, JPEG, TIFF) and the 25 MB limit are checked before sending, and the API's refusals (too large, not a recognised type, archived case) are shown in words; an archived case shows its files but no uploader;
- every document shows its processing status, and the list refreshes itself while anything is queued or processing;
- a flagged document has a warning badge and lists what is uncertain (stage, page, message), so it never reads as clean; a failed one shows why;
- download (through the API, with the session), retry for failed or flagged documents, and delete after a confirmation;
- `/documents` lists all of the user's documents with a link to each case.

Built against the documents contract (#100) with stubbed API calls; the end-to-end check waits for the API (#101). Only `apps/web` changed. The new Urdu strings need native review (#105). Plan: `plans/0050`.

### Document uploads, storage and jobs in the API (#101)
The API half of roadmap A8, on the #100 contract:
- uploads to a case, up to 25 MB, with the type taken from the file's bytes (PDF, DOCX, PNG, JPEG, TIFF); anything else is a 415 and nothing is stored;
- files in a blob store outside the web root (`fs` driver on the Compose `uploads` volume; `s3` waits for demo hosting), downloads only through the API after the ownership check;
- pg-boss jobs: `document.ingest` submits each attempt to services/ai and polls it one step at a time, logs every stage per attempt, and retries up to 3 attempts before a document is `failed`, never dropped; `document.purge` removes the chunks, the file and the row after a delete;
- every status change goes through `setDocumentStatus`, the hook for notifications (#103).

pg-boss can't create its own schema as `caseguard_app` (ADR-0007), so `bootstrap.sql` now creates `pgboss`; an existing volume needs `pnpm db:rebootstrap`. services/ai has no ingestion yet (Stream C), so a real upload currently ends `failed` with "processing service is unavailable". Plan: `plans/0049`.

### Notifications: store, routes and the header bell (FR-NOT-1, #103)
- apps/api keeps each user's notifications in `app.notifications` and serves the contract's list, mark-read and mark-all-read; another user's notification is a 404.
- The header has a bell again. It asks for the unread count once a minute and shows a dot only when something is unread, so the dot `plans/0017` worried about is never permanent. It opens a sheet listing what happened to which document, in English or Urdu, each linking to its case.
- The document jobs (#101) create one, in the same transaction as the status change, when a document enters `done`, `flagged` or `failed`; never for `queued` or `processing`. A deleted document's notifications stay, with the filename, and lose only the link to it.

The new Urdu strings need native review (#105). Plan: `plans/0051`.

## 2026-11-21

### Contracts for precedents, drafting and the linter (#209)
The three remaining M3 screens (#106, #107, #108) were waiting on operations that didn't exist. One contract PR now adds all of them, so that three tracks can be built in parallel without conflicts in the specs.
- **Precedents.** Search is hybrid retrieval plus one graph hop, with every hit labelled `retrieved` or `graph_derived` and its graph flags (ADR-0011). A judgment's relationships come with provenance and status.
- **Drafting.** Templates for the bail application, plaint and legal notice. Drafts can be filled from a case and are saved with a version (409 if stale). AI assist for a section puts its citations through the trust layer. Drafts export to DOCX and PDF.
- **Linter.** It is deterministic and read-only (ADR-0012). Rule sets cite their sources, and a stored report keeps the text as sent, with its SHA-256.

Plan: `plans/0052`.

### Knowledge graph and precedent search in services/ai (#210)
The graph now exists in Postgres (ADR-0003). Migration `0002_graph` adds the entity and edge tables of PRD §9.1. `pnpm ai:graph-build` fills them from what the collector already gives us: cited cases, cited laws, connected cases, and citations and section references found in the text. Every edge records where it came from, how (`metadata` or `regex`) and how sure we are. `OVERRULES` edges come only from explicit metadata, never from inference. Re-running the build changes nothing.
- **Precedent search** is hybrid retrieval over judgments, then one graph hop (ADR-0011). Hits found through the graph are labelled `graph_derived` with the edge that brought them in (FR-PREC-3), and an overruled judgment is flagged.
- **Relationships** of a judgment come with provenance and status (FR-PREC-4).
- A corpus dump restore now empties the graph, which is derived data; rebuild it afterwards.

Plan: `plans/0053`.

### Precedent search in the API (#211)
`POST /precedents/search` and `GET /precedents/{sourceId}/relationships` now work as api.v1 says, built against a mocked services/ai (#210 serves the real thing).
- Each search gets a fresh `requestId` and is audited in the table research uses, so no new migration was needed: the query goes in `question`, and the hits (origin, `via`, flags) go in `response_text` as the graph context (§13.3).
- The search calls no model, so it shares research's rate limit but not its AI-enabled check.
- services/ai's 404 stays a 404 for relationships. Any other failure, or a malformed answer, is a 503.

Plan: `plans/0054`.

### Precedent search screen (#106)
`/precedents` is now a real screen, built against the contract with fetch mocked (#210 and #211 serve it).
- Results are labelled by origin. A graph-derived judgment says which edge brought it in and from which result (FR-PREC-3), and sits indented under that result.
- Flags reuse research's `FlagChips` and statuses reuse `TrustBadge`, so `overruled` looks the same on both screens (FR-TRUST-10).
- The relationships panel lists each edge with its provenance and status (FR-PREC-4). Area is free text until the web reads the case taxonomy.

The new Urdu strings need native review (#105). Plan: `plans/0055`.

### Drafting in services/ai (#212)
The drafting studio needs templates and an AI assist that cannot slip past the trust layer. The per-citation checks moved out of research into `trust/verify.py` first, with research unchanged, so drafting runs the same existence, support and status rules into the same store (FR-TRUST-10). Three versioned YAML templates (bail application under s.497/498 CrPC, plaint under Order VII CPC, legal notice) map their fields to case fields. Section assist writes one audit trace per request and never stores the instruction or the fields. No migration was needed. Plan: `plans/0056`.

### Drafts in the API (#213)
Drafts are stored in `app.drafts` (migration `0014_drafts`). A draft created with a case is filled from it, using the field mapping in each template. Saves use a version number, so two tabs can't silently overwrite each other (409). Assist applies the same AI access, provider allow-list and user-key rules as research, and it records which citations it issued for each draft, so a save accepts only those markers. Citation statuses are never copied: `getDraft` and the DOCX/PDF export read each one from the trust store at the time (FR-TRUST-10). Plan: `plans/0057`.

### Drafting studio in the web app (#107)
`/drafting` replaces its "coming soon" page. Users pick a template and optionally a case, which fills the particulars. They then edit plain-text sections and can ask AI to draft any assistable section. Suggestions show their citations with the same chips and statuses as research, so a status looks identical everywhere (FR-TRUST-10). Saving handles a concurrent save with a reload, drafts export to DOCX and PDF, and the case dashboard lists the case's drafts. Plan: `plans/0058`.

### The procedural linter's engine and rule sets (#214)
The first step of Track L (plan `0052`): services/ai now answers `GET /ai/v1/lint/rulesets` and `POST /ai/v1/lint`.
- Two versioned YAML rule sets, bail application first (ss.497 and 498 CrPC), then the plaint (Order VII CPC, verified under Order VI r.15). A rule cites its provision only where one plainly underlies it; FIR particulars, the prayer, the affidavit and similar practice requirements have `source: null`, which the web shows as "no rule source identified".
- The engine is pure and deterministic (ADR-0012): no database and no model, so it works with AI features off. Spans are UTF-16 offsets for the web, and `inputSha256` proves the text was not changed.
- Every rule has a seeded-defect test that produces exactly its finding, and the complete fixtures lint clean.

Next: lint reports in apps/api (#215) and the `/linter` screen (#108). Plan: `plans/0059`.

### Lint reports in the API (#215)
The second step of Track L (plan `0052`): apps/api stores lint reports in `app.lint_reports` (migration `0015_lint_reports`, number reserved; `0014` is Track D's drafts) and serves the contract's rule sets and `/lint-reports` routes.
- A report keeps the text exactly as sent. It is stored only when services/ai's SHA-256 matches apps/api's own hash of that text, so a stored report always describes the text it holds (FR-LINT-3).
- Reports can be saved to one of the user's active cases (FR-CASE-5) and listed per case for the dashboard. Another user's report is a 404.
- `draftId` is only recorded for now. Checking that it is the caller's draft needs Track D's table, so it is a follow-up.

Plan: `plans/0060`.

### The procedural linter screen (#108)
The last step of Track L (plan `0052`). `/linter` is no longer a placeholder:
- paste a bail application or plaint, or load a `.txt` file (read in the browser), and lint it;
- findings are grouped by kind and severity, and each one cites its rule's source or says none was identified (FR-LINT-2);
- clicking a finding highlights where it is in a read-only copy of the text, which is shown exactly as linted (FR-LINT-3);
- a report can be saved to a case, and the case dashboard lists the case's lint reports (FR-CASE-5).

Every lint is kept as a report, because `POST /lint-reports` is the only lint operation in api.v1. Saving an existing report to a case re-creates it in the case and deletes the old one, since the contract has no way to move a report. Built against the contract with the API stubbed, like #102. The new Urdu strings need native review (#105). Plan: `plans/0061`.

## 2026-11-27

### The published corpus dump restores, and a Colab notebook for low-RAM laptops (#240)
Restored `dumps/2026-11-22` (56,658 documents, 60,062 chunks, bge-m3) into a dev database and rebuilt the graph: 66,330 entities and 11,885 edges.
- **Revision gap:** the dump was made at AI migration `0001`, and `staging` is at `0002`. `0002` only adds the graph tables, which the dump never contains, so `alembic stamp 0001` → `data:pull` → `alembic stamp 0002` restores it safely. The steps are in `session-handoff.md`. The real fix is to publish the dump again from current `staging`.
- **8 GB laptops:** they can't load the AI service's three models (about 5 GB together) next to Docker, and `huggingface_hub` restarts a stalled 2.3 GB download from zero. `notebooks/colab-ai-service.ipynb` runs `services/ai` on a free Colab T4 instead. It restores the dump, runs the smoke tests, and can expose the service to the local api through a Cloudflare quick tunnel, guarded by `AI_SERVICE_TOKEN`. How to use it: `local-setup.md`, "Low on RAM?".
- **Stale statuses:** set plans 0017–0038, 0041 and 0044, and the Stream A roadmap, to match what is merged.

## 2026-11-28

### Corpus dump re-published at AI migration 0002 (#240)
Published `dumps/2026-11-28` (tag `dump/2026-11-28`) from `staging` at AI migration `0002`, with a clean tree. It holds the same corpus as `dumps/2026-11-22`: 56,658 documents, 60,062 chunks, bge-m3. `latest` now resolves to it, so `pnpm data:pull -- --dump latest` restores without the `alembic stamp 0001` → pull → `alembic stamp 0002` workaround from 2026-11-27, and that workaround is gone from `session-handoff.md`.

### Corpus dump re-published at AI migration 0003
Migration `0003` (#253, `ai.ingestions`) made the 0002 dump refuse to restore: `data:pull --dump` and Colab step 5 both stopped with "the dump is at 0002 and the code at 0003". Published `dumps/2026-11-28-2` (tag `dump/2026-11-28-2`) from `staging` at `0003`. It holds the same corpus (56,658 documents, 60,062 chunks, bge-m3), and `latest` resolves to it. #261 also lets the Colab notebook restore across 0001/0002 → 0003, because 0003 adds only `ai.ingestions`, which a dump never contains.

### The answer path on NVIDIA NIM over the real laws (#192)
The questions went from the laptop to `POST /ai/v1/research/answer`, through the Colab notebook's tunnel. The setup was services/ai on a T4, dump `2026-11-28`, `allowedProviders: ["nvidia-nim"]`, and `nvidia/nemotron-3.5-super-vl-120b-a12b` for both generation and the judge. There were 10 questions, 8 on the seed laws and 2 off-corpus. Times include the support check.

| Question | Time | Answerable | Citations (locator: status) |
|---|---|---|---|
| PPC s. 302 punishment | 41 s | yes | s. 302: needs_review (one marker for a 115-word claim) |
| CrPC s. 497 bail | ~50 s | **HTTP 503** ×3 | none: the model spent its whole 4,096-token budget reasoning |
| Contract Act s. 73 | 45 s | yes | s. 73: verified, s. 73: needs_review, s. 74: verified |
| Specific Relief s. 12 | 68 s | yes | s. 12 ×5: needs_review (support uncertain) |
| CPC s. 115 revision | 39 s | yes | para 113: verified, paras 8-11: needs_review |
| Limitation s. 5 | 33 s | yes | s. 5: verified |
| QSO art. 38 | 42 s | yes | head-note: verified, **s. 39**: verified, head-note: verified |
| FRDLA s. 3 | 60 s | yes | s. 3: 1 verified, 4 needs_review. **The answer was cut off** (`finish=length`) |
| India BNS 2023 (off-corpus) | 29 s | **no** | none |
| EU GDPR (off-corpus) | 28 s | **no** | none |

- **Answer format:** every answered question came back with well-formed `[[c:<id>]]` markers. As many markers parsed as there were citations. The HTTP response doesn't carry `invalid_markers` or the finish reason, so invalid markers weren't counted. The finish reasons above come from the service log.
- **Fixed in #265:** the 503 and the cut-off answer. A call that stops at `finish=length` on the default budget is retried once with twice the budget.
- **Re-test after #265** (Colab on `cf19e91`): CrPC s. 497 now answers, HTTP 200 in 76.5 s with 6 citations (2 verified, 4 needs_review), where it was a 503 every time before. The first try after the merge still failed, because the notebook's step 3 never updated an existing clone (#267). The answer's second sentence misreads the s. 497 proviso: it says bail "may be refused unless" the accused is a woman, a minor and so on, where the proviso lets the court release such persons. Its citations came back `needs_review`/`fail`, so the trust layer flagged it. The citations point to `para 442` and head-notes, not `s. 497` (#263).
- **Open:**
  - #263: CrPC and CPC have no section ids, hence `paras 8-11`.
  - The QSO question cited art. 39 and head-notes instead of art. 38, so retrieval missed the gold article.
  - The judge passed QSO citations whose NLI support score was 0.005–0.09 as `verified`. Check that against the 20% spot check (PRD §11).
  - A whole multi-clause sentence still gets one marker (plan 0067).

### Evaluation test set frozen (#22)
`eval/testset` (PR #264) has 60 dev and 40 held-out extractive questions. Each split is half civil and half criminal, and 10% of each is off-corpus. The team reviewed the held-out questions, and the set is frozen: `FROZEN.sha256` holds `74a663ef…`, and the commit is tagged `eval-heldout-v1`. The corpus behind it was first pinned as `dumps/2026-11-28-3` (`dump/eval-frozen-1`). After #263 it was re-pinned as `dumps/2026-11-28-4` (`dump/eval-frozen-2`), before any measured run. Follow-ups:
- #268: the 8 as-of questions, which go in dev once the curated versions exist.
- #105: the 15 Urdu phrasings.

### Statute section ids fixed, corpus re-published (#263)
Before this fix:
- CrPC and CPC were `kind='other'`, so they were never split by section. The collector's type guess missed titles that start with "Code of …".
- The PPC's contents were read as its body: the "end of contents" check counted "11." as a "1.". So PPC `34`, `53`, `82`, `84` and `96` pointed at contents entries.
- PPC s. 375 had two nested amendment marks and got no chunk of its own.

PR #272 fixed all three, and re-chunking now keeps the vector of any chunk whose text didn't change. On Colab (T4, dump `2026-11-28-3` restored):
- Reloading the seed laws updated 2 documents, CrPC and CPC.
- `ingest.embed` (chunker version 2) re-chunked all 56,658 documents into 60,769 chunks. It embedded only 1,688 of them and kept 59,081 vectors, in 707 s.
- `eval.testset check --corpus` gives `ok` with no section_id warnings, down from 20.

The result is published as `dumps/2026-11-28-4` (tags `dump/2026-11-28-4` and `dump/eval-frozen-2`). Through the tunnel, CrPC s. 497 now cites `s. 497` (verified) instead of `para 442`, and CPC s. 115 cites `s. 115` (verified).

### The judge can't lift a near-zero-NLI citation (#270)
In the #192 run, the QSO art. 38 question's three citations came back `verified` with `support_method: nli+llm`, though NLI gave them P(entailment) 0.0046, 0.0054 and 0.0911. One cited art. 39. NLI was `uncertain`, so the judge was asked, and its `pass` replaced the NLI result outright.
- **Rule:** a judge `pass` counts only when P(entailment) ≥ `SUPPORT_LLM_PASS_FLOOR` (default 0.2). Below it, or with no score, support stays `uncertain`, so the citation is `needs_review`. A judge `fail` always stands.
- **Audit:** `checks.judge_verdict` keeps the judge's own verdict, so the 20% spot check (PRD §11) can compare it with the final one. The verifier version is now `m2-support-2`.
- **Calibration:** 0.2 is a TBD-13 default. Check it against the judge spot check when the eval harness runs.
- **Not fixed here:** retrieval returned art. 39 instead of art. 38. That is a retrieval miss, not a trust-layer one.

### Sprint 3, Wave 1 in parallel: SEC-8, temporal data, eval runner (2026-11-29)
Three worktree agents worked at the same time, each with its own test database on the Docker Postgres.
- **#274 SEC-8 (PR #278).** Marker leakage tests in services/ai and apps/api found no leak. Gap noted: apps/api `GET /sources/{id}` sends every id to services/ai unfiltered, which is safe only because services/ai serves corpus documents alone. A test pins that, and #101 should add a proper case check.
- **#275 Temporal data layer (PR #277).** Migration 0004, the `temporal/` package and amendment edges. Review fixes: an amendment or repeal must fall on a version boundary (unless it `needs_confirmation`, or is dated before the earliest version), so `as_of` can't return repealed text as current; a stale amending-document id no longer breaks the graph build. Real section histories are for the team, and #268 waits on them.
- **#276 Eval runner (PR #279).** B0, B1 and B2 with deterministic metrics. `eval-frozen-2` is pinned by chunker version 2, 56,658 documents and 60,769 chunks, not by Alembic head. The local dev DB is chunker v1, so restore `dumps/2026-11-28-4` before any measured run. Only B0 has run on a real model (NIM, 3 questions, 1/3 correct); on NIM, B2 took more than 45 minutes for 3 questions.
- **Environment notes.** `infra/db/sql/bootstrap.sql` resets the cluster-wide `caseguard_app`/`caseguard_ai` passwords, so a test database must be bootstrapped with the `.env` passwords, or the password lines removed. Use `127.0.0.1` rather than `localhost` in test database URLs, because pytest hung with `localhost`.

### Sprint 3, Wave 2: Urdu flow and temporal wiring (2026-11-29)
The two ran one after the other, because both change `answer.py` and `hybrid.py`.
- **#281 Urdu / Roman-Urdu flow (PR #282).** Detection is 130/130 on the test set (100 English questions, 15 Urdu and 15 Roman-Urdu phrasings). There is no measured FR-LANG-1 run on `eval-frozen-2` yet. Run `pnpm eval:run -- --language ur` and `compare-lang` once the dev DB is restored from `dumps/2026-11-28-4`.
- **#283 Temporal wiring (PR #284).** The `temporal` block is stored in `ai.verifications.checks.temporal` instead of a new column, so there is no migration. Only the fake fixture act exercises the wiring until the team curates real histories (#268).
- **For review:**
  - A section that was not in force on the date doesn't change the citation's trust status. The `temporal` block says it, but there's no blocking flag.
  - `temporal.message` is English only; the web shows its own translated labels.
  - Drafting citations carry no `temporal` block.
  - The new Urdu badge and `asOfNote` strings need a native speaker (#105).
- The build agent's connection dropped mid-task once. It was resumed with its worktree intact, so no work was lost.

### After sprint 3: prep for the team-blocked issues, SCP probe, first FR-LANG-1 run (2026-11-29)
- **#200 area classifier.** `pnpm ai:classify-areas` on `dumps/2026-11-28-4` labelled all 56,649 judgments, but only 665 got an area, so 98.8% are `unclassified`.
  - 50,137 are head-note-only records with no head-note.
  - 5,465 cite no statute the rules know.
  - The 200-judgment review sample is in `eval/area-review/` (PR #287). Coverage is #295.
- **#268 temporal.** The corpus holds no amending acts, but the Pakistan Code PDFs print amendment footnotes, and `full_text` keeps them. `docs/engineering/temporal-worksheet.md` (PR #289) lists the leads for 11 sections, for example PPC 489F "Ins. by Ord. 85 of 2002" and CrPC 497 Act VIII of 2011. The team checks them against the amending acts.
- **#105 Urdu.** The review sheet and the apply script are in (PR #286).
- **#17 SCP probe** (from a home network): HTTP 403 on `robots.txt` and on all four endpoints. The source is now `blocked_by_site` and ships disabled (PR #290).
- **FR-LANG-1, first run.** Colab T4, `dumps/2026-11-28-4`, B2, NIM `nemotron-3.5-super-vl-120b-a12b`, rows `dev-008,dev-017,dev-026` (`--ids`, PR #288):

| Run | correct | precision | gold in context | p50 ms | compare-lang vs en |
|---|---|---|---|---|---|
| en | 1.000 | 0.800 | 1.000 | 13,747 | - |
| ur | 1.000 | 0.667 | 1.000 | 34,084 | **matched 3/3** |
| roman_ur | 0.333 | 1.000 | 0.333 | 61,573 | **matched 1/3** |

  - Urdu script matches English.
  - Roman Urdu misses the gold section in retrieval on dev-008 ("Chori ki saza kya hai?") and dev-017, but the same rows work in Urdu script. The suspects are the `translate-v1` output or the dense search on the Roman-Urdu original (#292).
  - Several Urdu and Roman-Urdu answer calls first ran out of the 4,096-token budget; the retry with double the budget answered (#265 logic).
  - The full run on all phrasings is #293.
- **Environment.**
  - The local B2 run on CPU was stopped for low memory, so run evals on Colab.
  - The Colab notebook refused the 0003 dump on 0004 code, which PR #291 fixed. Local `pnpm data:pull` still refuses it (#294).
  - Local commands hang on `localhost`, so use `127.0.0.1` in `AI_DATABASE_URL`.
  - A test-database bootstrap had reset the dev role passwords. They're set back to the `.env` values.

### #292 Roman-Urdu retrieval, the FR-LANG-1 measured run (#293), temporal follow-ups (#296) (2026-11-30)
- **#292 (PR #302, plan 0081).** The cause was the dense search, not `translate-v1`. A diagnosis on Colab ranked the gold section three ways for the 7 dev rows:
  - Roman Urdu: the translation was correct on 7/7, but with the original embedded the gold section was in bge-m3's dense top 50 on **0/7**. With the English embedded it ranked #1–2 on 7/7.
  - Urdu script: the original was already #1–2 on 7/7.
  - So only Urdu script now passes its original to the dense search. Roman Urdu is searched in English throughout.
- **#293, FR-LANG-1 measured run** (plan 0083). Colab T4 driven through Playwright, `dumps/2026-11-28-4`, B2, NIM `nemotron-3.5-super-vl-120b-a12b`. The code is `17b866b`, which equals staging `6c47161` for `services/ai` and the test set.

| Split | Run | correct | precision | gold in context | p50 ms | compare-lang vs en |
|---|---|---|---|---|---|---|
| dev (7) | en | 1.000 | 0.579 | 1.000 | 17,594 | - |
| dev (7) | ur | 0.857 → **1.000** after rerun | 0.688 | 1.000 | 21,913 | matched 5/6 → **6/7** |
| dev (7) | roman_ur | **1.000** (was 0.333) | 0.636 | **1.000** (was 0.333) | 40,411 | **matched 5/7** (was 1/3) |
| held-out (8) | en | 1.000 | 0.750 | 1.000 | 28,504 | - |
| held-out (8) | ur | 0.750 | 0.818 | 0.875 | 38,120 | matched 5/8 |
| held-out (8) | roman_ur | 0.750 → **0.875** after rerun | 0.611 | 0.857 | 37,471 | matched 6/7 → **6/8** |

  - **Reruns.** Two rows failed with the NIM flake "empty answer (the model used its whole budget reasoning)": dev `dev-026` in ur and held-out `heldout-030` in roman_ur. Each was rerun once and answered correctly.
  - **"differs" rows.** Most still cite the gold section and differ from English only in side citations:
    - dev-040: en adds CA s.53 and SRA s.19;
    - dev-049: roman_ur adds LA s.4;
    - heldout-021: ur adds CA s.2;
    - heldout-030 (roman_ur rerun): adds SRA s.16, s.22 and s.15.
  - **Real misses.**
    - `heldout-031` (SRA s.42), in ur and roman_ur: the translations are correct, but the gold section doesn't reach the context. Follow-up #303, to be diagnosed on new dev rows, not on the held-out row.
    - `heldout-030` in ur: the gold section was in context, but the model cited nothing.
  - `llm_budget_exhausted` retries still appear on the judge and generation roles, and the retries usually answer.
- **#296, temporal follow-ups (PR #304, plan 0082).**
  - A `not_in_force` section now raises the blocking `repealed` flag (PRD §7). `VERIFIER_VERSION` is `m2-temporal-1`.
  - `temporal.message` is documented as an English diagnostic.
  - Drafting citations carry the temporal block and show the badge. Statutes with no recorded history, which today means all of them, show "Current text only" in drafting too.
- **Environment.**
  - The Chrome extension is on a different account from Colab, so Colab was driven through Playwright, with the user signing in.
  - The local Postgres on 5433 was down, so the DB tests ran in CI. The #296 agent also used a throwaway pgvector container.

### #303 Urdu SRA s.42 retrieval, GUIDE.md (2026-12-01)
- **Merged:** #304 (#296), #305 (closed #293), #306 (`GUIDE.md` and the README refresh) and #307 (#303).
- **#303 (PR #307, plan 0084).** The held-out row was not read. New dev rows `dev-061`/`dev-062` (SRA s.42) and `dev-063`/`dev-064` (PPC s.411, s.447) reproduced it. A Colab diagnosis (T4, `dumps/2026-11-28-4`, NIM) found three causes:
  - The sparse search never ranked SRA s.42 in its top 50, in any language. Unnormalised `ts_rank_cd` favoured long judgments. A retrieval-only sweep over the 58 answerable dev rows in English:

| `ts_rank_cd` normalisation | Gold in sparse top 50 | Gold in final 8 |
|---|---|---|
| 0 (before) | 43/58 | 54/58 |
| **1** (chosen) | **53/58** | 54/58 |
| 2 | 50/58 | 54/58 |
| 32 | 43/58 | 54/58 |

  - `translate-v1` read *dad rasi* as "evidence" and *mudakhlat-e-beja* as "interference"; `translate-v2` adds a legal glossary.
  - Embedding the Urdu-script original was never better than the English translation and missed PPC s.447 on `dev-064`, so every search now reads the translation.
- **Measured** (B2, the 11 phrased dev rows, commit `93030ba`):

| Run | correct | gold in context | precision | compare-lang vs en |
|---|---|---|---|---|
| en | 10/11 | 0.909 | 0.750 | - |
| ur | 10/11 | 1.000 | 0.778 | matched 7/10 |
| roman_ur | 11/11 | 1.000 | 0.667 | matched 7/11 |

  - The ur error on `dev-040` is the NIM empty-answer flake.
  - "differs" rows only add or drop side citations, or are rows English misses.
  - Still open: `dev-062` misses in English (#308); the `heldout-031` recheck is for the next measured run.
- **Environment.**
  - Colab through Playwright: Monaco auto-indents multi-line inserts, so code goes in as one `exec(base64...)` line. A fresh VM ran setup steps 1–6 in about 8 minutes.
  - The local machine had under 1 GB of RAM free, so no model runs locally.

### One-click launcher (#316), the SRA s.42 English miss (#308) (2026-12-01 to 12-02)
- **Launcher** (#316, PR #318, plan 0085). `start.bat` and `stop.bat` call `scripts/launch.mjs`.
  - **Colab mode:** with `COLAB_AI_URL` set, only the api and web start, and the api is pointed at Colab through its environment.
  - **Stopping:** Windows 11 opens `start` windows as Windows Terminal tabs, which can't be found by title. Each tab records its PID instead, and stop kills that process tree.
  - **Verified** in local mode, and against the real Colab notebook: `/api/v1/ready` reported `ai: up`, and a research question came back cited through the tunnel.
  - **CI lessons:** branch names must start with `feature/`, not `feat/`. TruffleHog flags credential-shaped test URLs such as `u:p@localhost` and scans every commit in a PR, so the branch was squashed and the PR reopened as #318.
- **#308** (PR #319, plan 0086). `dev-062`'s gold (SRA s.42 proviso) was 16th in the sparse list and absent from the dense one, so RRF left it out of the fused top 20. A new `pnpm eval:sweep` measured the options on Colab:

| Variant | en gold in final 8 | lost | gained | ur / roman_ur | candidates |
|---|---|---|---|---|---|
| k20 (before) | 55/58 | – | – | 11/11, 11/11 | 20 |
| k40 | 56/58 | dev-014 | dev-009, dev-062 | 11/11, 11/11 | 40 |
| **k20 + sparse floor 20** | **56/58** | **–** | **dev-062** | 11/11, 11/11 | 28.9 |

  - Floor 16 also worked, but 16 is exactly `dev-062`'s sparse rank. 20 matches `FUSED_K`.
  - `dev-014` sits at 8 after reranking. It's the row to watch.
- **Environment.**
  - Models don't fit in the laptop's RAM ("paging file is too small"), so the sweeps ran in Colab, pasted in by hand. The first account ran out of Colab credits, and the second needed setup steps 1–6 only.
  - The local `services/ai` venv lacked the `ocr` extra (Pillow). `uv sync --all-extras --dev` fixed it, and the TIFF test passes again.
- Still open for us: the `heldout-031` recheck (#303) in the next measured run. #295 waits on the team's labelling (#311).

### Held-out misses reproduced on dev: #303 roman_ur, #321 (2026-12-02 to 12-03)
- **The measured held-out run** (staging `1225b04`, results on #303) left two misses: `heldout-031` (SRA s.42) in roman_ur, and `heldout-005` (PPC s.378) in en, which became **#321**. Neither held-out phrasing was read.
- **Dev rows 065–070** (PR #322, plan 0087). `eval:testset check` caught my first s.378 row as a word-for-word duplicate of a held-out question, so it was reworded. The check does its job.
- **Findings** (Colab sweeps):
  - **#303 reproduces on `dev-067` roman_ur.** The translation is faithful, but the question has no "title" or "plaintiff". Dense ranks the gold 28th, and sparse misses it.
  - **#321 does not reproduce.** The s.378 definition rows rerank the gold 5th, 1st and 1st.
  - **`dev-065` en is a new miss.** Its sparse rank is 26, beyond the floor of 20.

| Variant | en final (64) | lost | gained | roman_ur (14) | candidates |
|---|---|---|---|---|---|
| **k20+s20 (kept)** | 61 | – | – | 13 | 28.9 |
| k20+s20+d30 | 61 | dev-014 | dev-009 | 14 | 45.1 |
| k20+s30 | 62 | – | dev-065 | 13 | 37.1 |

  - **Decision: keep the defaults.** Every dense floor costs `dev-014` (8th → 9th), the same as `FUSED_K` 40 did. Sparse floor 30 would be fitted to one row (rank 26) and costs 28% more reranking.
- **CI.** A GitHub Actions outage on 2026-12-02 left #322 with no checks until it ended. TruffleHog then failed on a ghcr.io image pull (not a finding), and a re-run passed. The PR title type must be `test`/`feat`/…; `eval` is only a scope.
- **Next.** #321: scenario-style dev rows that never say "theft". #303: query expansion, or deeper reranking that keeps `dev-014`. Then one measured held-out run for both.

### Statute-vocabulary query rewrite, on by default (#303, PR #325, plan 0089) (2026-12-03 to 12-06)
- **What.** A new prompt `rewrite-v1` turns the English question (for Urdu and Roman Urdu, the translation) into one line of statute-vocabulary search terms. It never adds a section number. `hybrid.retrieve(extra_queries=)` fuses a dense list and a sparse list per extra query into RRF. The floors, the trace and the cross-encoder still read the original question, so the rewrite only adds candidates. `PipelineConfig.rewrite` is **on by default**. If the rewrite fails or comes back empty, retrieval searches the question alone.
- **Retrieval sweep** (dev, k20+s20; gold section in the final 8):

| lang | off | on | lost | gained |
|---|---|---|---|---|
| en (70) | 63 | 66 | none | dev-009, 065, 071 |
| ur (17) | 15 | 15 | none | none |
| roman_ur (17) | 14 | 15 | none | dev-067 |

- **B2 answers, en, 78 rows:**
  - correct: 0.910 → 0.936
  - citation precision: 0.798 → 0.842
  - recall: 0.900 → 0.929
  - no row went from ok to miss
  - p50 latency: 12 s → 18 s
- **ur and roman_ur** (rewrite on only): both 0.824 correct, 14/17.
  - Both miss dev-072 and dev-073.
  - ur also has an ERR on dev-026 (the generation token budget ran out).
  - roman_ur also misses dev-062. Its gold section was retrieved, but the model cited nothing.
- **Still open under #303.** dev-072 and dev-073 (plain-language SRA s.42) miss in every language: even the rewrite doesn't reach the section. The held-out recheck (heldout-031; heldout-005 for #321) waits for the next measured run.
- **Lessons.**
  - The DB tests are skipped locally without `AI_TEST_DATABASE_URL`. The first CI run failed in about 50 of them, because their fake gateways scripted only the answer call. The fakes now give the rewrite an empty reply (`gateway.rewrites`).
  - PowerShell 5.1 `Get-Content | Set-Content -Encoding utf8` garbled a plan file's `·`/`–`. Edit files with an editor tool or Python with an explicit `encoding="utf-8"`.

### Native review of Urdu/Roman-Urdu evaluation questions (#313, PR #333, plan 0092) (2026-12-10)
- **Dev review.** Applied the supplied native-reviewed phrasings to all 17 dev rows with Urdu and Roman-Urdu, including reviewer corrections, and set `needs_native_review` to `false`.
- **Held-out review.** Recorded verdicts for all eight held-out rows on #313. The native reviewer confirmed them, including the precision improvement suggested for heldout-010. The frozen `heldout.jsonl` and `FROZEN.sha256` were not changed.
- **Checker and docs.** The testset checker now accepts cleared review flags on dev rows, requires a status for translated rows, and prevents clearing held-out review flags. Updated the testset README and added coverage for each behavior.
- **Validation.** `pnpm eval:testset -- check`, focused testset tests (15 passed), Ruff check/format, and all required PR checks passed. The full AI pytest suite was stopped locally at 46% after over seven minutes with no failures reported; CI's AI pytest job passed.
