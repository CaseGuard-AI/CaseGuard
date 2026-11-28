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
    // services/ai serves corpus documents only: a case document is never a source (404).
    getSource: async (id) => {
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
  });

  async function newCase(token: string) {
    const res = await as(token).post("/cases", { title: "State v. Ahmed" });
    expect(res.status).toBe(201);
    return res.body.id as string;
  }

  /** Alice's case with its private marker document, and her answer and draft that cite it. */
  async function aliceWithMarker() {
    const caseId = await newCase(alice.token);
    const documentId = randomUUID();
    caseDocs.set(`${alice.userId}:${caseId}`, {
      documentId,
      text: `The client's confidential statement: ${MARKER}`,
    });
    const conversation = (await as(alice.token).post("/conversations", { caseId })).body
      .id as string;
    const asked = await as(alice.token).post(`/conversations/${conversation}/messages`, {
      question: "What governs bail?",
    });
    expect(asked.status).toBe(201);
    const draft = (
      await as(alice.token).post("/drafts", { templateId: "bail_application", caseId })
    ).body.id as string;
    const assisted = await as(alice.token).post(`/drafts/${draft}/sections/grounds/assist`, {});
    expect(assisted.status).toBe(200);
    // The control: within her own case, Alice does get her marker back.
    expect(leaks(asked.body)).toBe(true);
    expect(leaks(assisted.body)).toBe(true);
    const cited = [...citations.values()].filter((c) => c.sourceId === documentId);
    expect(cited).toHaveLength(2);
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
      const id = (await as(bob.token).post("/conversations", body)).body.id as string;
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
      const id = (await as(bob.token).post("/drafts", body)).body.id as string;
      const res = await as(bob.token).post(`/drafts/${id}/sections/grounds/assist`, {});
      expect(res.status).toBe(200);
      expect(leaks(res.body)).toBe(false);
      expect(leaks((await as(bob.token).get(`/drafts/${id}`)).body)).toBe(false);
    }
    expectBobsScopes([bobsCase]);
    expect(leaks((await as(bob.token).get("/drafts")).body)).toBe(false);
    for (const res of [
      await as(bob.token).get(`/drafts/${a.draft}`),
      await as(bob.token).post(`/drafts/${a.draft}/sections/grounds/assist`, {}),
      await as(bob.token).get(`/drafts/${a.draft}/export`),
    ]) {
      expect(res.status).toBe(404);
      expect(leaks(res.body)).toBe(false);
    }
  });

  it("sources: Alice's citations and case document are 404 to Bob, before services/ai is asked", async () => {
    const a = await aliceWithMarker();
    for (const id of a.citationIds) {
      const res = await as(bob.token).get(`/citations/${id}`);
      expect(res.status).toBe(404);
      expect(leaks(res.body)).toBe(false);
    }
    expect(citationLookups.filter((id) => a.citationIds.includes(id))).toEqual([]);
    const source = await as(bob.token).get(`/sources/${a.documentId}`);
    expect(source.status).toBe(404);
    expect(leaks(source.body)).toBe(false);
    // The control: Alice can read her own citation.
    const own = await as(alice.token).get(`/citations/${a.citationIds[0]}`);
    expect(own.status).toBe(200);
    expect(leaks(own.body)).toBe(true);
  });
});
