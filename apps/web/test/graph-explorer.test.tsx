import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../messages/en.json";
import { deriveSectionId } from "../src/components/precedents/source-viewer";

// The Radix switch measures itself; jsdom has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const nav = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.search) }));

const m = en.Precedents;
const J1 = "11111111-1111-4111-8111-111111111111";
const J2 = "22222222-2222-4222-8222-222222222222";
const J3 = "33333333-3333-4333-8333-333333333333";
const CRPC = "44444444-4444-4444-8444-444444444444";
const STATUTE = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const AMEND = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const EDGE_CITE_J = "55555555-5555-4555-8555-555555555555";
const EDGE_CITE_SEC = "66666666-6666-4666-8666-666666666666";
const EDGE_OVERRULE = "77777777-7777-4777-8777-777777777777";
const EDGE_AMEND = "88888888-8888-4888-8888-888888888888";
const EDGE_COURT = "99999999-9999-4999-8999-999999999999";
const EDGE_UNLINKED = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
const REQ = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";

const retrievedHit = {
  sourceId: J1,
  title: "Zephyr (Applicant) VS The State",
  citation: "2020 SCMR 100",
  court: "Sindh High Court",
  decidedOn: "2020-03-01",
  origin: "retrieved",
  via: null,
  flags: [],
  locator: "para 4",
  snippet: "Bail under section 497 Cr.P.C. is granted where the case calls for further inquiry.",
  score: 1,
};

const graphHit = {
  sourceId: J2,
  title: "Older (Appellant) VS The State",
  citation: "PLD 2019 SC 50",
  court: "Supreme Court of Pakistan",
  decidedOn: "2019-01-10",
  origin: "graph_derived",
  via: { edgeId: EDGE_CITE_J, type: "CITES_JUDGMENT", relatedSourceId: J1, sectionLabel: null },
  flags: ["overruled"],
  locator: null,
  snippet: null,
  score: 0.66,
};

const siblingHit = {
  sourceId: J3,
  title: "Sibling (Applicant) VS The State",
  citation: "2023 YLR 11",
  court: "Lahore High Court",
  decidedOn: "2023-05-12",
  origin: "graph_derived",
  via: {
    edgeId: EDGE_CITE_SEC,
    type: "CITES_SECTION",
    relatedSourceId: J1,
    sectionLabel: "s.497 CrPC",
  },
  flags: [],
  locator: null,
  snippet: null,
  score: 0.33,
};

const richRelationships = {
  sourceId: J1,
  items: [
    {
      id: EDGE_CITE_J,
      type: "CITES_JUDGMENT",
      direction: "outgoing",
      other: { entityType: "judgment", sourceId: J2, label: "PLD 2019 SC 50" },
      provenance: {
        documentId: J1,
        extractionMethod: "regex",
        confidence: 0.7,
        humanConfirmed: false,
      },
      verificationStatus: "unverified",
      validFrom: "2020-03-01",
      validTo: "2024-06-15",
      recordedAt: "2026-11-21T10:00:00Z",
    },
    {
      id: EDGE_CITE_SEC,
      type: "CITES_SECTION",
      direction: "outgoing",
      other: { entityType: "section", sourceId: CRPC, label: "s.497 CrPC" },
      provenance: {
        documentId: J1,
        extractionMethod: "metadata",
        confidence: 0.92,
        humanConfirmed: true,
      },
      verificationStatus: "verified",
      validFrom: null,
      validTo: null,
      recordedAt: "2026-11-21T10:00:00Z",
    },
    {
      id: EDGE_OVERRULE,
      type: "OVERRULES",
      direction: "incoming",
      other: { entityType: "statute", sourceId: STATUTE, label: "Criminal Procedure Code 1898" },
      provenance: {
        documentId: J1,
        extractionMethod: "human",
        confidence: 1,
        humanConfirmed: true,
      },
      verificationStatus: "verified",
      validFrom: "2022-01-01",
      validTo: null,
      recordedAt: "2026-11-21T10:00:00Z",
    },
    {
      id: EDGE_AMEND,
      type: "AMENDS",
      direction: "incoming",
      other: { entityType: "amendment_act", sourceId: AMEND, label: "CrPC Amendment Act 2021" },
      provenance: {
        documentId: AMEND,
        extractionMethod: "metadata",
        confidence: 0.95,
        humanConfirmed: true,
      },
      verificationStatus: "verified",
      validFrom: "2021-07-01",
      validTo: null,
      recordedAt: "2026-11-21T10:00:00Z",
    },
    {
      id: EDGE_COURT,
      type: "CONNECTED_CASE",
      direction: "outgoing",
      other: { entityType: "court", sourceId: null, label: "Sindh High Court" },
      provenance: {
        documentId: null,
        extractionMethod: "metadata",
        confidence: 0.85,
        humanConfirmed: false,
      },
      verificationStatus: "needs_review",
      validFrom: null,
      validTo: null,
      recordedAt: "2026-11-21T10:00:00Z",
    },
    {
      id: EDGE_UNLINKED,
      type: "CITES_JUDGMENT",
      direction: "incoming",
      other: { entityType: "judgment", sourceId: null, label: "2018 YLR 77" },
      provenance: {
        documentId: null,
        extractionMethod: "human",
        confidence: 1,
        humanConfirmed: true,
      },
      verificationStatus: "needs_review",
      validFrom: null,
      validTo: null,
      recordedAt: "2026-11-21T10:00:00Z",
    },
  ],
};

const j2Relationships = {
  sourceId: J2,
  items: [
    {
      id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
      type: "CITES_SECTION",
      direction: "outgoing",
      other: { entityType: "section", sourceId: CRPC, label: "s. 337-F PPC" },
      provenance: {
        documentId: J2,
        extractionMethod: "regex",
        confidence: 0.8,
        humanConfirmed: false,
      },
      verificationStatus: "unverified",
      validFrom: null,
      validTo: null,
      recordedAt: "2026-11-21T10:00:00Z",
    },
  ],
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": status < 400 ? "application/json" : "application/problem+json" },
  });
const problem = (status: number) => json({ type: "about:blank", title: "Error", status }, status);

type Seen = { method: string; path: string; search: string; body: unknown };
type Route = (seen: Seen) => Response | Promise<Response> | undefined;

async function renderPrecedents(route: Route) {
  const seen: Seen[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const url = new URL(request.url);
      const text = request.method === "GET" ? "" : await request.text();
      const entry: Seen = {
        method: request.method,
        path: url.pathname.replace("/api/v1", ""),
        search: url.search,
        body: text ? JSON.parse(text) : undefined,
      };
      seen.push(entry);
      return route(entry) ?? problem(404);
    }),
  );
  vi.resetModules();
  const { PrecedentSearch } = await import("@/components/precedents/precedent-search");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="Asia/Karachi">
        <PrecedentSearch />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
  return seen;
}

function searchFor(query: string) {
  fireEvent.change(screen.getByRole("searchbox", { name: m.search.label }), {
    target: { value: query },
  });
  fireEvent.click(screen.getByRole("button", { name: m.search.submit }));
}

const defaultRoutes: Route = ({ method, path, search }) => {
  if (method === "POST" && path === "/precedents/search") {
    return json({ requestId: REQ, hits: [retrievedHit, graphHit, siblingHit], graphAvailable: true });
  }
  if (method === "GET" && path === `/precedents/${J1}/relationships`) {
    return json(richRelationships);
  }
  if (method === "GET" && path === `/precedents/${J2}/relationships`) {
    return json(j2Relationships);
  }
  if (method === "GET" && path === `/sources/${CRPC}`) {
    if (search.includes("sectionId=497")) {
      return json({
        id: CRPC,
        kind: "statute",
        title: "Code of Criminal Procedure, 1898",
        officialUrl: "https://pakistancode.gov.pk/english/crpc",
        sourceTier: 1,
        language: "en",
        excerpt: "497. When bail may be taken in case of non-bailable offence.",
        exactPassageFound: true,
        matchedLocator: "Section 497",
        retrievedAt: "2026-10-01T00:00:00Z",
      });
    }
    return json({
      id: CRPC,
      kind: "statute",
      title: "Pakistan Penal Code, 1860",
      officialUrl: "https://pakistancode.gov.pk/english/ppc",
      sourceTier: 1,
      language: "en",
      exactPassageFound: false,
    });
  }
  if (method === "GET" && path === `/sources/${J1}`) {
    return json({
      id: J1,
      kind: "judgment",
      title: retrievedHit.title,
      citation: retrievedHit.citation,
      court: retrievedHit.court,
      decidedOn: retrievedHit.decidedOn,
      officialUrl: "https://supremecourt.gov.pk/j1",
      sourceTier: 2,
      thirdParty: true,
      headnoteOnly: true,
      language: "en",
      exactPassageFound: false,
    });
  }
  if (method === "GET" && path === `/sources/${J2}`) {
    return json({
      id: J2,
      kind: "judgment",
      title: graphHit.title,
      citation: graphHit.citation,
      court: graphHit.court,
      officialUrl: "javascript:alert(1)",
      language: "en",
      exactPassageFound: false,
    });
  }
  return undefined;
};

beforeEach(() => {
  nav.search = "";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("deriveSectionId helper", () => {
  it("normalizes section numbers only when entityType is section", () => {
    expect(deriveSectionId("section", "s.497 CrPC")).toBe("497");
    expect(deriveSectionId("section", "s. 337-F PPC")).toBe("337-F");
    expect(deriveSectionId("section", "Art. 199 Constitution")).toBe("199");
    expect(deriveSectionId("judgment", "s.497 CrPC")).toBeUndefined();
    expect(deriveSectionId(undefined, "s.497 CrPC")).toBeUndefined();
  });
});

describe("Interactive Knowledge Graph Explorer", () => {
  it("switches from List View to Interactive Graph View and renders all 5 entity types plus solid and dashed edges", async () => {
    await renderPrecedents(defaultRoutes);
    searchFor("bail");
    await screen.findByRole("list", { name: m.results.label });

    fireEvent.click(screen.getByRole("button", { name: m.views.graph }));

    const canvas = await screen.findByTestId("graph-canvas");
    await waitFor(() => {
      expect(canvas.querySelectorAll('[data-entity-type="judgment"]').length).toBeGreaterThanOrEqual(3);
      expect(canvas.querySelectorAll('[data-entity-type="section"]').length).toBeGreaterThanOrEqual(1);
      expect(canvas.querySelectorAll('[data-entity-type="statute"]').length).toBeGreaterThanOrEqual(1);
      expect(canvas.querySelectorAll('[data-entity-type="court"]').length).toBeGreaterThanOrEqual(1);
      expect(canvas.querySelectorAll('[data-entity-type="amendment_act"]').length).toBeGreaterThanOrEqual(1);
    });

    // Verified / human-confirmed edges use solid strokes, unverified / graph-derived use dashed.
    const solidEdge = canvas.querySelector(`[data-graph-edge="${EDGE_CITE_SEC}"]`)!;
    const dashedEdge = canvas.querySelector(`[data-graph-edge="${EDGE_CITE_J}"]`)!;
    expect(solidEdge.getAttribute("data-edge-style")).toBe("solid");
    expect(dashedEdge.getAttribute("data-edge-style")).toBe("dashed");
    expect(solidEdge.querySelectorAll("path")[1].getAttribute("stroke-dasharray")).toBeNull();
    expect(dashedEdge.querySelectorAll("path")[1].getAttribute("stroke-dasharray")).toBe("6 4");

    // Legend lists all 5 entity types.
    const legend = screen.getByLabelText(m.graph.legend);
    for (const label of Object.values(m.relationships.entityTypes)) {
      expect(within(legend).getByText(label)).toBeTruthy();
    }
  });

  it("updates SVG transform on Zoom In, Zoom Out, Fit, and Reset and filters nodes and edges cleanly", async () => {
    await renderPrecedents(defaultRoutes);
    searchFor("bail");
    await screen.findByRole("list", { name: m.results.label });
    fireEvent.click(screen.getByRole("button", { name: m.views.graph }));

    const canvas = await screen.findByTestId("graph-canvas");
    await waitFor(() => {
      expect(canvas.querySelector('[data-graph-node="entity:section:s.497 crpc"]')).toBeTruthy();
    });

    const viewport = screen.getByTestId("graph-viewport");
    const initialTransform = viewport.getAttribute("transform");
    expect(initialTransform).toContain("scale(1)");

    fireEvent.click(screen.getByRole("button", { name: m.graph.zoomIn }));
    expect(viewport.getAttribute("transform")).toContain("scale(1.2)");

    fireEvent.click(screen.getByRole("button", { name: m.graph.zoomOut }));
    expect(viewport.getAttribute("transform")).toContain("scale(1)");

    fireEvent.click(screen.getByRole("button", { name: m.graph.fit }));
    expect(viewport.getAttribute("transform")).not.toBe(initialTransform);

    fireEvent.click(screen.getByRole("button", { name: m.graph.reset }));
    expect(viewport.getAttribute("transform")).toBe(initialTransform);

    // Filter by entity type chip (Section only).
    const entityFilterBar = screen.getByRole("group", { name: m.graph.filterEntities });
    fireEvent.click(within(entityFilterBar).getByRole("button", { name: m.relationships.entityTypes.section }));
    expect(canvas.querySelectorAll('[data-graph-node]').length).toBe(1);
    expect(canvas.querySelector('[data-entity-type="section"]')).toBeTruthy();

    // Reset entity filter and filter by edge type chip (Overrules only).
    fireEvent.click(within(entityFilterBar).getByRole("button", { name: m.graph.all }));
    const edgeFilterBar = screen.getByRole("group", { name: m.graph.filterEdges });
    fireEvent.click(within(edgeFilterBar).getByRole("button", { name: m.edgeTypes.OVERRULES }));
    expect(canvas.querySelectorAll('[data-graph-edge]').length).toBe(1);
    expect(canvas.querySelector('[data-edge-type="OVERRULES"]')).toBeTruthy();

    // Text filter matching nothing shows empty state.
    fireEvent.change(screen.getByRole("searchbox", { name: m.graph.searchPlaceholder }), {
      target: { value: "nonexistent-case-xyz" },
    });
    expect(screen.getByText(m.graph.empty)).toBeTruthy();
  });

  it("selects nodes via click and Enter key, forwards sectionId to SourceViewer, and shows honest notices", async () => {
    const seen = await renderPrecedents(defaultRoutes);
    searchFor("bail");
    await screen.findByRole("list", { name: m.results.label });
    fireEvent.click(screen.getByRole("button", { name: m.views.graph }));

    const canvas = await screen.findByTestId("graph-canvas");
    const sectionNode = await waitFor(() => {
      const el = canvas.querySelector('[data-graph-node="entity:section:s.497 crpc"]');
      expect(el).toBeTruthy();
      return el as Element;
    });

    // Keyboard Enter activation on the section SVG node.
    fireEvent.keyDown(sectionNode, { key: "Enter" });

    const inspector = screen.getByRole("complementary", { name: m.graph.selectedNode });
    expect(within(inspector).getByText("s.497 CrPC")).toBeTruthy();
    expect(within(inspector).getByText(m.graph.graphDerivedBadge)).toBeTruthy();

    // Opening source record forwards normalized sectionId=497 and renders matched excerpt + locator.
    fireEvent.click(within(inspector).getByRole("button", { name: m.graph.openSource }));
    expect(await within(inspector).findByText("Code of Criminal Procedure, 1898")).toBeTruthy();
    expect(
      within(inspector).getByText("497. When bail may be taken in case of non-bailable offence."),
    ).toBeTruthy();
    expect(within(inspector).getByText("Matched passage: Section 497")).toBeTruthy();
    expect(
      seen.some((s) => s.path === `/sources/${CRPC}` && s.search === "?sectionId=497"),
    ).toBe(true);

    // Selecting an unlinked node (sourceId === null) shows honest notInCorpus message.
    const unlinkedNode = screen.getByRole("button", { name: "2018 YLR 77" });
    fireEvent.click(unlinkedNode);
    expect(within(inspector).getByText(m.graph.notInCorpus)).toBeTruthy();
    expect(within(inspector).queryByRole("button", { name: m.graph.openSource })).toBeNull();

    // Selecting J2 lets user focus relationships on J2 and shows overruled FlagChip.
    const j2Node = screen.getByRole("button", { name: graphHit.title });
    fireEvent.click(j2Node);
    expect(within(inspector).getByText(en.Trust.flags.overruled)).toBeTruthy();
    fireEvent.click(within(inspector).getByRole("button", { name: m.graph.focusNode }));
    await waitFor(() => {
      expect(seen.some((s) => s.path === `/precedents/${J2}/relationships`)).toBe(true);
    });
  });

  it("blocks unsafe javascript: officialUrl and shows honest exactPassageUnavailable notice", async () => {
    await renderPrecedents(defaultRoutes);
    searchFor("bail");
    await screen.findByRole("list", { name: m.results.label });
    fireEvent.click(screen.getByRole("button", { name: m.views.graph }));

    const j2Node = await screen.findByRole("button", { name: graphHit.title });
    fireEvent.click(j2Node);

    const inspector = screen.getByRole("complementary", { name: m.graph.selectedNode });
    fireEvent.click(within(inspector).getByRole("button", { name: m.graph.openSource }));

    expect(await within(inspector).findByText(m.source.exactPassageUnavailable)).toBeTruthy();
    expect(within(inspector).queryByRole("link", { name: m.source.official })).toBeNull();
  });

  it("inspects an edge with provenance, confidence, validity dates, disclaimer, and opens provenance source", async () => {
    const seen = await renderPrecedents(defaultRoutes);
    searchFor("bail");
    await screen.findByRole("list", { name: m.results.label });
    fireEvent.click(screen.getByRole("button", { name: m.views.graph }));

    const canvas = await screen.findByTestId("graph-canvas");
    const edgeEl = await waitFor(() => {
      const el = canvas.querySelector(`[data-graph-edge="${EDGE_CITE_J}"]`);
      expect(el).toBeTruthy();
      return el as Element;
    });

    fireEvent.click(edgeEl);

    const inspector = screen.getByRole("complementary", { name: m.graph.selectedEdge });
    expect(within(inspector).getByText(m.edgeTypes.CITES_JUDGMENT)).toBeTruthy();
    expect(within(inspector).getByText(m.relationships.methods.regex)).toBeTruthy();
    expect(within(inspector).getByText("70%")).toBeTruthy();
    expect(within(inspector).getByText(m.relationships.no)).toBeTruthy();
    expect(within(inspector).getByText(m.graph.unverifiedWarning)).toBeTruthy();
    expect(within(inspector).getByText(m.graph.trustDisclaimer)).toBeTruthy();
    expect(within(inspector).getByText(/Valid from/i)).toBeTruthy();
    expect(within(inspector).getByText(/Valid until/i)).toBeTruthy();

    fireEvent.click(within(inspector).getByRole("button", { name: m.graph.openProvenance }));
    expect(await within(inspector).findByText(new RegExp(m.source.thirdParty))).toBeTruthy();
    expect(within(inspector).getByText(new RegExp(m.source.headnoteOnly))).toBeTruthy();
    expect(within(inspector).getByText(m.source.exactPassageUnavailable)).toBeTruthy();
    // Provenance source request omits query params when no sectionId/locator/chunkId exists.
    expect(seen.some((s) => s.path === `/sources/${J1}` && s.search === "")).toBe(true);
  });

  it("opens directly into Interactive Graph from ?source=&label= deep-link and handles loading and error states", async () => {
    nav.search = `?source=${J1}&label=${encodeURIComponent("2020 SCMR 100")}`;
    let resolvePending: ((res: Response) => void) | undefined;
    await renderPrecedents((req) => {
      if (req.path === `/precedents/${J1}/relationships`) {
        return new Promise<Response>((resolve) => {
          resolvePending = resolve;
        }) as unknown as Response;
      }
      return defaultRoutes(req);
    });

    expect(screen.getByText(m.graph.loading)).toBeTruthy();
    resolvePending?.(json(richRelationships));
    await waitFor(() => {
      expect(screen.queryByText(m.graph.loading)).toBeNull();
    });

    cleanup();
    let failMode = false;
    const seen = await renderPrecedents((req) => {
      if (failMode && req.path === `/precedents/${J1}/relationships`) return problem(503);
      return defaultRoutes(req);
    });

    // Graph Explorer loads immediately without submitting a search form.
    const canvas = await screen.findByTestId("graph-canvas");
    expect(screen.getByRole("button", { name: m.views.graph }).getAttribute("aria-pressed")).toBe(
      "true",
    );
    await waitFor(() => {
      expect(seen.some((s) => s.path === `/precedents/${J1}/relationships`)).toBe(true);
      expect(canvas.querySelector('[data-entity-type="statute"]')).toBeTruthy();
    });

    // Also verifies 503 error state on relationships fetch.
    cleanup();
    failMode = true;
    await renderPrecedents((req) => {
      if (req.path === `/precedents/${J1}/relationships`) return problem(503);
      return defaultRoutes(req);
    });
    expect((await screen.findByRole("alert")).textContent).toBe(m.graph.error);
  });

  it("renders validTo and Open provenance source inside RelationshipsPanel", async () => {
    const seen = await renderPrecedents(defaultRoutes);
    searchFor("bail");
    await screen.findByRole("list", { name: m.results.label });

    fireEvent.click(
      screen.getByRole("button", { name: `Show the relationships of ${retrievedHit.title}` }),
    );

    const outgoing = await screen.findByRole("region", { name: m.relationships.outgoing });
    const row = outgoing.querySelector(`[data-relationship="${EDGE_CITE_J}"]`) as HTMLElement;
    expect(within(row).getByText(/Valid until/i)).toBeTruthy();

    fireEvent.click(within(row).getByRole("button", { name: m.relationships.openProvenance }));
    expect(await screen.findByText(/Tier 2/)).toBeTruthy();
    expect(seen.some((s) => s.path === `/sources/${J1}` && s.search === "")).toBe(true);
  });
});
