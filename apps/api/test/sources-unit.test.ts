import request from "supertest";
import { describe, expect, it, vi } from "vitest";
import { createApp, type AppDeps } from "../src/app.js";
import { signAccessToken } from "../src/auth/tokens.js";
import { createLogger } from "../src/lib/logger.js";
import { documentDeps, noIngestion } from "./stubs.js";

const SECRET = "x".repeat(32);
const SOURCE_ID = "11111111-1111-4111-8111-111111111111";
const CHUNK_ID = "22222222-2222-4222-8222-222222222222";
const USER_ID = "33333333-3333-4333-8333-333333333333";
const ACCOUNT_ID = "44444444-4444-4444-8444-444444444444";

async function bearer() {
  return `Bearer ${await signAccessToken({ userId: USER_ID, accountId: ACCOUNT_ID, role: "lawyer" }, SECRET)}`;
}

function makeApp(getSource: AppDeps["ai"]["getSource"]) {
  const ai: AppDeps["ai"] = {
    ...noIngestion,
    info: async () => ({ service: "caseguard-ai", version: "test" }),
    answer: async () => {
      throw new Error("not used");
    },
    getCitation: async () => {
      throw new Error("not used");
    },
    getSource,
  };
  return createApp({
    env: {
      CORS_ORIGIN: "http://localhost:3000",
      JWT_SECRET: SECRET,
      RESET_URL_BASE: "http://localhost:3000/reset-password",
    },
    logger: createLogger("silent", false),
    db: { query: (async () => ({ rows: [] })) as never },
    orm: {} as AppDeps["orm"],
    ai,
    mailer: { send: async () => {} },
    ...documentDeps(),
  });
}

describe("GET /api/v1/sources/:sourceId", () => {
  it("calls getSource without query args when none are provided", async () => {
    const getSource = vi.fn(async () => ({
      id: SOURCE_ID,
      kind: "statute" as const,
      title: "Pakistan Penal Code",
      officialUrl: "https://pakistancode.gov.pk/ppc",
      language: "en" as const,
    }));
    const res = await request(makeApp(getSource))
      .get(`/api/v1/sources/${SOURCE_ID}`)
      .set("Authorization", await bearer());
    expect(res.status).toBe(200);
    expect(getSource).toHaveBeenCalledTimes(1);
    expect(getSource.mock.calls[0]).toEqual([SOURCE_ID]);
  });

  it("forwards valid chunkId, sectionId, and locator query params to services/ai", async () => {
    const getSource = vi.fn(async () => ({
      id: SOURCE_ID,
      kind: "statute" as const,
      title: "Code of Criminal Procedure",
      officialUrl: "https://pakistancode.gov.pk/crpc",
      language: "en" as const,
      excerpt: "Section 497. When bail may be taken in case of non-bailable offence.",
      exactPassageFound: true,
      matchedChunkId: CHUNK_ID,
      matchedLocator: "s. 497",
    }));
    const res = await request(makeApp(getSource))
      .get(`/api/v1/sources/${SOURCE_ID}`)
      .query({ chunkId: CHUNK_ID, sectionId: "497", locator: "s. 497" })
      .set("Authorization", await bearer());
    expect(res.status).toBe(200);
    expect(res.body.exactPassageFound).toBe(true);
    expect(getSource).toHaveBeenCalledWith(SOURCE_ID, {
      chunkId: CHUNK_ID,
      sectionId: "497",
      locator: "s. 497",
    });
  });

  it("rejects malformed chunkId query param with HTTP 400", async () => {
    const getSource = vi.fn();
    const res = await request(makeApp(getSource))
      .get(`/api/v1/sources/${SOURCE_ID}?chunkId=not-a-uuid`)
      .set("Authorization", await bearer());
    expect(res.status).toBe(400);
    expect(getSource).not.toHaveBeenCalled();
  });
});
