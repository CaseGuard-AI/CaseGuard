import { randomUUID } from "node:crypto";
import pg from "pg";
import request from "supertest";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import {
  AiHttpError,
  type AiClient,
  type AnswerRequest,
  type Citation,
  type DraftSectionRequest,
  type DraftTemplate,
  type Scope,
} from "../src/clients/ai.js";
import { createDb } from "../src/db/client.js";
import { migrateUp } from "../src/db/migrate.js";
import { createLogger } from "../src/lib/logger.js";
import { documentDeps, noIngestion } from "./stubs.js";

// SEC-8 (PRD §9), #274: user A's case holds a marker; user B must never receive it through ask,
// drafts, citations or sources. The fake AI follows services/ai: it returns a case's private
// passage only when the scope it receives names that case *and* its owner, and it serves
// citations by id alone (as ai.v1 does), so apps/api's own checks are what is under test.
// Runs as caseguard_app against a bootstrapped database (CI sets APP_TEST_DATABASE_URL).
const url = process.env.APP_TEST_DATABASE_URL;
const PASSWORD = "correct horse battery";
const MARKER = "zebraquokka"; // a word no public document contains
const PUBLIC_SOURCE = "22222222-2222-4222-8222-222222222222";

const BAIL: DraftTemplate = {
  id: "bail_application",
  version: "1",
  title: "Bail application (s.497/498 CrPC)",
  description: "Bail after or before arrest.",
  fields: [{ key: "offences", label: "Offences", required: true, caseField: "relevantLaws" }],
  sections: [
    {
      key: "grounds",
      heading: "Grounds for bail",
      required: true,
      assistable: true,
      guidance: "g",
    },
  ],
};

const leaks = (value: unknown) => JSON.stringify(value ?? null).includes(MARKER);

describe.skipIf(!url)("SEC-8: user A's marker never reaches user B (#274)", () => {
  let pool: pg.Pool;
  let app: ReturnType<typeof createApp>;
  let alice: { token: string; userId: string };
  let bob: { token: string; userId: string };
  /** `${userId}:${caseId}` → the private document of that case, as services/ai holds it. */
  let caseDocs: Map<string, { documentId: string; text: string }>;
  let citations: Map<string, Citation>; // the fake trust store, readable by id alone
  let scopes: { route: "answer" | "draft"; scope: Scope }[];
  let citationLookups: string[];
  let sourceLookups: string[];

  /** What services/ai retrieves for a scope: only the caller's own allowed cases. */
  function retrieve(scope: Scope) {
    return scope.allowedCaseIds.flatMap((caseId) => {
      const doc = caseDocs.get(`${scope.userId}:${caseId}`);
      return doc ? [doc] : [];
    });
  }

  function respond(scope: Scope) {
    const cited: Citation[] = [
      { sourceId: PUBLIC_SOURCE, claim: "Bail is governed by s. 497 CrPC", quote: "released" },
      ...retrieve(scope).map((d) => ({ sourceId: d.documentId, claim: d.text, quote: d.text })),
    ].map(({ sourceId, claim, quote }) => {
      const c: Citation = {
        id: randomUUID(),
        sourceId,
        claim,
        quote,
        verification: {
          status: "verified",
          flags: [],
          lastVerifiedAt: "2026-11-01T00:00:00.000Z",
          checks: { existence: "pass", support: "pass", currency: "current" },
        },
      };
      citations.set(c.id, c);
      return c;
    });
    return { text: cited.map((c) => `${c.claim} [[c:${c.id}]].`).join(" "), citations: cited };
  }

  const ai: AiClient = {
    ...noIngestion,
    info: async () => ({ service: "caseguard-ai", version: "test" }),
    answer: async (req: AnswerRequest) => {
      scopes.push({ route: "answer", scope: req.scope });
      return { requestId: req.requestId, answerable: true, language: "en", ...respond(req.scope) };
    },
    draftSection: async (req: DraftSectionRequest) => {
      scopes.push({ route: "draft", scope: req.scope });
      return { requestId: req.requestId, ...respond(req.scope) };
    },
    listDraftTemplates: async () => ({ items: [BAIL] }),
    getCitation: async (id) => {
      citationLookups.push(id);
      const found = citations.get(id);
      if (!found) throw new AiHttpError(`/ai/v1/citations/${id}`, 404);
      return structuredClone(found);
    },
    // As services/ai does: corpus documents only, so a case document is never a source (404).
    getSource: async (id) => {
      sourceLookups.push(id);
      if (id !== PUBLIC_SOURCE) throw new AiHttpError(`/ai/v1/sources/${id}`, 404);
      return {
        id,
        kind: "statute",
        title: "Code of Criminal Procedure, 1898",
        officialUrl: "https://pakistancode.gov.pk/english/crpc",
        language: "en",
      };
    },
  };

  async function register(email: string) {
    const res = await request(app)
      .post("/api/v1/auth/register")
      .send({ email, password: PASSWORD, name: email.split("@")[0] });
    expect(res.status).toBe(201);
    return { token: res.body.accessToken as string, userId: res.body.user.id as string };
  }

  const as = (token: string) => ({
    get: (path: string) =>
      request(app).get(`/api/v1${path}`).set("Authorization", `Bearer ${token}`),
    post: (path: string, body?: object) =>
      request(app)
        .post(`/api/v1${path}`)
        .set("Authorization", `Bearer ${token}`)
        .send(body ?? {}),
    put: (path: string, body: object) =>
      request(app).put(`/api/v1${path}`).set("Authorization", `Bearer ${token}`).send(body),
  });

  /** POST that must create: asserts 201 before the body is read. */
  async function create(token: string, path: string, body: object) {
    const res = await as(token).post(path, body);
    expect(res.status).toBe(201);
    return res.body;
  }

  async function newCase(token: string) {
    const res = await as(token).post("/cases", { title: "State v. Ahmed" });
    expect(res.status).toBe(201);
    return res.body.id as string;
  }

  /**
   * Alice's case with its private marker document; her conversation (titled with the marker)
   * and answer citing it; and her draft, saved with the marker in its title and with the
   * assisted section, marker citation included, as its body.
   */
  async function aliceWithMarker() {
    const caseId = await newCase(alice.token);
    const documentId = randomUUID();
    caseDocs.set(`${alice.userId}:${caseId}`, {
      documentId,
      text: `The client's confidential statement: ${MARKER}`,
    });
    const conversation = (
      await create(alice.token, "/conversations", { caseId, title: `Ahmed ${MARKER}` })
    ).id as string;
    const asked = await as(alice.token).post(`/conversations/${conversation}/messages`, {
      question: "What governs bail?",
    });
    expect(asked.status).toBe(201);
    const created = await create(alice.token, "/drafts", {
      templateId: "bail_application",
      caseId,
    });
    const draft = created.id as string;
    const assisted = await as(alice.token).post(`/drafts/${draft}/sections/grounds/assist`, {});
    expect(assisted.status).toBe(200);
    const saved = await as(alice.token).put(`/drafts/${draft}`, {
      version: created.version,
      title: `Bail for ${MARKER}`,
      caseId,
      fields: created.fields,
      sections: [{ key: "grounds", body: assisted.body.text }],
    });
    expect(saved.status).toBe(200);
    const cited = [...citations.values()].filter((c) => c.sourceId === documentId);
    expect(cited).toHaveLength(2); // one from the answer, one from the draft
    const draftCitation = cited.find((c) => assisted.body.text.includes(c.id))!.id;

    // The controls: Alice herself gets her marker from every route Bob is checked on.
    expect(leaks(asked.body)).toBe(true);
    expect(leaks((await as(alice.token).get("/conversations")).body)).toBe(true);
    expect(leaks((await as(alice.token).get(`/conversations/${conversation}`)).body)).toBe(true);
    expect(leaks((await as(alice.token).get("/drafts")).body)).toBe(true);
    expect(leaks((await as(alice.token).get(`/drafts/${draft}`)).body)).toBe(true);
    citationLookups = [];
    const exported = await as(alice.token).get(`/drafts/${draft}/export?format=docx`);
    expect(exported.status).toBe(200);
    expect(citationLookups).toContain(draftCitation); // the export does read the citation
    citationLookups = [];
    sourceLookups = [];
    return { caseId, documentId, conversation, draft, citationIds: cited.map((c) => c.id) };
  }

  const setProviders = (enabled: string[]) =>
    pool.query("UPDATE app.providers SET enabled = (id = ANY($1::text[]))", [enabled]);

  beforeAll(async () => {
    pool = new pg.Pool({ connectionString: url, max: 4 });
    await migrateUp(pool);
  });

  beforeEach(async () => {
    await pool.query("TRUNCATE app.accounts CASCADE");
    await setProviders(["ollama"]);
    caseDocs = new Map();
    citations = new Map();
    scopes = [];
    citationLookups = [];
    sourceLookups = [];
    app = createApp({
      env: {
        CORS_ORIGIN: "http://localhost:3000",
        JWT_SECRET: "j".repeat(32),
        RESET_URL_BASE: "http://localhost:3000/reset-password",
      },
      logger: createLogger("silent", false),
      db: pool,
      orm: createDb(pool),
      ai,
      mailer: { send: async () => {} },
      ...documentDeps(),
    });
    alice = await register("alice@example.com");
    bob = await register("bob@example.com");
  });

  afterAll(async () => {
    await pool.query("TRUNCATE app.accounts CASCADE");
    await setProviders(["ollama"]);
    await pool.end();
  });

  /** Every scope apps/api sent for Bob: his own user id, and only his own cases. */
  const expectBobsScopes = (bobsCases: string[]) => {
    const sent = scopes.filter((s) => s.scope.userId !== alice.userId);
    expect(sent.length).toBeGreaterThan(0);
    for (const { scope } of sent) {
      expect(scope.userId).toBe(bob.userId);
      expect(scope.allowedCaseIds.every((c) => bobsCases.includes(c))).toBe(true);
    }
    expect(scopes.filter((s) => s.scope.userId === alice.userId)).toHaveLength(2); // the control
  };

  it("ask: Bob's answers, in his own case or none, never carry Alice's marker", async () => {
    const a = await aliceWithMarker();
    const bobsCase = await newCase(bob.token);
    // Alice's case id is refused outright, so it never reaches services/ai as Bob's scope.
    const foreign = await as(bob.token).post("/conversations", { caseId: a.caseId });
    expect(foreign.status).toBe(400);
    for (const body of [{}, { caseId: bobsCase }]) {
      const id = (await create(bob.token, "/conversations", body)).id as string;
      const res = await as(bob.token).post(`/conversations/${id}/messages`, {
        question: "What did the client say?",
      });
      expect(res.status).toBe(201);
      expect(leaks(res.body)).toBe(false);
      expect(leaks((await as(bob.token).get(`/conversations/${id}`)).body)).toBe(false);
    }
    expectBobsScopes([bobsCase]);
    expect(leaks((await as(bob.token).get("/conversations")).body)).toBe(false);
    // Alice's conversation is not his to read or to ask in.
    const read = await as(bob.token).get(`/conversations/${a.conversation}`);
    expect(read.status).toBe(404);
    expect(leaks(read.body)).toBe(false);
    const askIn = await as(bob.token).post(`/conversations/${a.conversation}/messages`, {
      question: "What did the client say?",
    });
    expect(askIn.status).toBe(404);
    expect(leaks(askIn.body)).toBe(false);
  });

  it("drafts: Bob's drafted sections never carry Alice's marker", async () => {
    const a = await aliceWithMarker();
    const bobsCase = await newCase(bob.token);
    const foreign = await as(bob.token).post("/drafts", {
      templateId: "bail_application",
      caseId: a.caseId,
    });
    expect([400, 404]).toContain(foreign.status);
    expect(leaks(foreign.body)).toBe(false);
    for (const body of [
      { templateId: "bail_application" },
      { templateId: "bail_application", caseId: bobsCase },
    ]) {
      const id = (await create(bob.token, "/drafts", body)).id as string;
      const res = await as(bob.token).post(`/drafts/${id}/sections/grounds/assist`, {});
      expect(res.status).toBe(200);
      expect(leaks(res.body)).toBe(false);
      expect(leaks((await as(bob.token).get(`/drafts/${id}`)).body)).toBe(false);
    }
    expectBobsScopes([bobsCase]);
    // Alice's saved draft carries the marker in its title, its section and its citation (see
    // the controls in aliceWithMarker); none of it reaches Bob's list, read or export.
    const list = await as(bob.token).get("/drafts");
    expect(list.status).toBe(200);
    expect(list.body.items).toHaveLength(2); // only his own two
    expect(leaks(list.body)).toBe(false);
    for (const res of [
      await as(bob.token).get(`/drafts/${a.draft}`),
      await as(bob.token).post(`/drafts/${a.draft}/sections/grounds/assist`, {}),
      await as(bob.token).get(`/drafts/${a.draft}/export?format=docx`),
    ]) {
      expect(res.status).toBe(404);
      expect(leaks(res.body)).toBe(false);
    }
    // The export of a draft that isn't his never reads Alice's citations from services/ai.
    expect(citationLookups.filter((id) => a.citationIds.includes(id))).toEqual([]);
  });

  it("citations: Alice's citations are 404 to Bob, before services/ai is asked", async () => {
    const a = await aliceWithMarker();
    for (const id of a.citationIds) {
      const res = await as(bob.token).get(`/citations/${id}`);
      expect(res.status).toBe(404);
      expect(leaks(res.body)).toBe(false);
    }
    expect(citationLookups.filter((id) => a.citationIds.includes(id))).toEqual([]);
    // The control: Alice can read her own citation.
    const own = await as(alice.token).get(`/citations/${a.citationIds[0]}`);
    expect(own.status).toBe(200);
    expect(leaks(own.body)).toBe(true);
  });

  // CONTRACT ASSUMPTION, not an apps/api check: GET /sources/:id has no case or owner check in
  // apps/api; every id goes through to services/ai. A case document stays private only because
  // services/ai serves corpus documents alone (pinned on that side by test_leakage.py
  // test_a_case_document_is_never_served_as_a_source). The scoped check for private case
  // documents (#101, see routes/sources.ts) should replace this with "404 before services/ai is
  // asked", as for citations above.
  it("sources: apps/api passes a case document id through; services/ai's 404 is what keeps it private", async () => {
    const a = await aliceWithMarker();
    const source = await as(bob.token).get(`/sources/${a.documentId}`);
    expect(sourceLookups).toEqual([a.documentId]); // apps/api asked services/ai, unfiltered
    expect(source.status).toBe(404); // services/ai's answer (the fake follows it), passed on
    expect(leaks(source.body)).toBe(false);
  });
});
