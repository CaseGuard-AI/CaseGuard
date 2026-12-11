import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { useState, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Citation, Source } from "@/components/research/queries";
import type { Numbered } from "@/components/research/sources-list";
import en from "../messages/en.json";
import ur from "../messages/ur.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...props }: { href: string; children: ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const C_GRAPH = "00000000-0000-4000-8000-000000000101";
const C_JUDGMENT = "00000000-0000-4000-8000-000000000102";
const C_STATUTE = "00000000-0000-4000-8000-000000000103";
const S_GRAPH = "00000000-0000-4000-8000-000000000201";
const S_JUDGMENT = "00000000-0000-4000-8000-000000000202";
const S_STATUTE = "00000000-0000-4000-8000-000000000203";
const S_PROV = "00000000-0000-4000-8000-000000000299";
const EDGE_ID = "00000000-0000-4000-8000-000000000301";

const graphCitation: Citation = {
  id: C_GRAPH,
  sourceId: S_GRAPH,
  claim: "An overruled bail precedent cannot be relied upon without review.",
  locator: "para 14",
  quote: "Bail must satisfy the test of further inquiry.",
  quoteLanguage: "en",
  verification: {
    status: "needs_review",
    flags: ["overruled"],
    lastVerifiedAt: "2026-11-20T10:00:00Z",
  },
  graphProvenance: {
    graphDerived: true,
    edgeId: EDGE_ID,
    edgeType: "OVERRULES",
    direction: "incoming",
    depth: 1,
    seedDocumentId: S_PROV,
    targetEntityId: "00000000-0000-4000-8000-000000000401",
    targetEntityLabel: "PLD 2018 SC 210",
    provenanceDocumentId: S_PROV,
    extractionMethod: "regex",
    confidence: 0.85,
    verificationStatus: "unverified",
    humanConfirmed: false,
  },
};

const directJudgmentCitation: Citation = {
  id: C_JUDGMENT,
  sourceId: S_JUDGMENT,
  claim: "Bail is granted when the case requires further inquiry.",
  locator: "para 4",
  quote: "The accused is admitted to bail.",
  quoteLanguage: "en",
  verification: {
    status: "verified",
    flags: [],
    lastVerifiedAt: "2026-11-20T10:00:00Z",
  },
};

const directStatuteCitation: Citation = {
  id: C_STATUTE,
  sourceId: S_STATUTE,
  claim: "Section 497 governs bail in non-bailable offences.",
  locator: "s. 497",
  verification: {
    status: "verified",
    flags: [],
    lastVerifiedAt: "2026-11-20T10:00:00Z",
  },
};

const sources: Record<string, Source> = {
  [S_GRAPH]: {
    id: S_GRAPH,
    kind: "judgment",
    title: "State v. Rashid",
    citation: "PLD 2018 SC 210",
    court: "Supreme Court of Pakistan",
    decidedOn: "2018-04-12",
    officialUrl: "https://supremecourt.gov.pk/pld-2018-sc-210",
    language: "en",
    excerpt: "Stored headnote summary for State v. Rashid.",
    exactPassageFound: false,
  },
  [S_JUDGMENT]: {
    id: S_JUDGMENT,
    kind: "judgment",
    title: "Tariq v. The State",
    citation: "2023 SCMR 450",
    court: "Supreme Court of Pakistan",
    decidedOn: "2023-06-01",
    officialUrl: "https://supremecourt.gov.pk/2023-scmr-450",
    language: "en",
    excerpt: "The accused is admitted to bail on further inquiry.",
    exactPassageFound: true,
    matchedLocator: "para 4",
  },
  [S_STATUTE]: {
    id: S_STATUTE,
    kind: "statute",
    title: "Code of Criminal Procedure, 1898",
    officialUrl: "https://pakistancode.gov.pk/english/crpc",
    language: "en",
    sourceTier: 1,
    exactPassageFound: true,
  },
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": status < 400 ? "application/json" : "application/problem+json" },
  });

const problem = (status: number) => json({ type: "about:blank", title: "Error", status }, status);

type SeenRequest = { method: string; path: string; search: string };

async function renderEvidence(
  items: Numbered[],
  locale: "en" | "ur" = "en",
  sourceOverrides: Record<string, Source> = sources,
) {
  const seen: SeenRequest[] = [];
  const citationMap = new Map(items.map((item) => [item.citation.id, item.citation]));

  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const request = input as Request;
    const url = new URL(request.url);
    const path = url.pathname.replace("/api/v1", "");
    seen.push({ method: request.method, path, search: url.search });

    if (request.method === "GET" && path.startsWith("/citations/")) {
      const id = path.slice("/citations/".length);
      const found = citationMap.get(id);
      return found ? json(found) : problem(404);
    }
    if (request.method === "GET" && path.startsWith("/sources/")) {
      const id = path.slice("/sources/".length);
      const found = sourceOverrides[id];
      return found ? json(found) : problem(404);
    }
    return problem(404);
  });

  vi.stubGlobal("fetch", fetchMock);
  vi.resetModules();

  const { SourcesList } = await import("@/components/research/sources-list");
  const { SourcePanel } = await import("@/components/research/source-panel");

  function Harness() {
    const [open, setOpen] = useState<Numbered | null>(null);
    return (
      <>
        <SourcesList items={items} onOpen={setOpen} />
        <SourcePanel item={open} onClose={() => setOpen(null)} />
      </>
    );
  }

  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });

  render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider
        locale={locale}
        messages={locale === "en" ? en : ur}
        timeZone="Asia/Karachi"
      >
        <Harness />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );

  return { seen, fetchMock };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Research Hub graph-derived evidence & passage navigation", () => {
  it("shows Graph-derived badge, TrustBadge, FlagChips, provenance card, disclaimer, and graph links", async () => {
    const { seen } = await renderEvidence([{ citation: graphCitation, n: 1 }]);

    const list = screen.getByRole("region", { name: en.Research.sources });
    await within(list).findByText("State v. Rashid");

    // SourcesList keeps TrustBadge primary and surfaces Graph-derived badge + FlagChips
    const graphBadge = list.querySelector('[data-graph-derived="true"]');
    expect(graphBadge).toBeTruthy();
    expect(graphBadge?.textContent).toBe(en.Research.source.graphDerived);
    expect(list.querySelector('[data-status="needs_review"]')).toBeTruthy();
    expect(within(list).getByText(en.Trust.flags.overruled)).toBeTruthy();

    // Opening the source panel forwards locator to /sources/{sourceId}
    fireEvent.click(within(list).getByRole("button"));
    const panel = await screen.findByRole("dialog");

    await waitFor(() => {
      expect(
        seen.some(
          (r) =>
            r.method === "GET" &&
            r.path === `/sources/${S_GRAPH}` &&
            new URLSearchParams(r.search).get("locator") === "para 14",
        ),
      ).toBe(true);
    });

    // Graph provenance card details
    const card = within(panel).getByRole("region", { name: en.Research.source.graphDerivedTitle });
    expect(within(card).getByText(en.Research.source.graphDerivedTitle)).toBeTruthy();
    expect(within(card).getByText(/Overrules/)).toBeTruthy();
    expect(within(card).getByText(/Incoming/)).toBeTruthy();
    expect(within(card).getByText("Traversal depth: hop 1")).toBeTruthy();
    expect(within(card).getByText("PLD 2018 SC 210")).toBeTruthy();
    expect(within(card).getByText(en.Precedents.relationships.methods.regex)).toBeTruthy();
    expect(within(card).getByText("85%")).toBeTruthy();
    expect(within(card).getByText(en.Research.source.graphNo)).toBeTruthy();
    expect(card.querySelector('[data-status="unverified"]')).toBeTruthy();
    expect(within(card).getByText(en.Research.source.graphDisclaimer)).toBeTruthy();

    const provenanceLink = within(card).getByRole("link", {
      name: en.Research.source.openProvenance,
    });
    expect(provenanceLink.getAttribute("href")).toBe(`/precedents?source=${S_PROV}`);

    const inspectLink = within(card).getByRole("link", {
      name: en.Research.source.inspectInGraph,
    });
    expect(inspectLink.getAttribute("href")).toBe(
      `/precedents?source=${S_GRAPH}&label=${encodeURIComponent("State v. Rashid")}`,
    );

    // Honest notice when exactPassageFound === false
    const passageNote = await within(panel).findByRole("note");
    expect(passageNote.textContent).toContain(en.Research.source.exactPassageUnavailable);
  });

  it("omits Graph-derived badge for direct citations while offering inspectInGraph for judgments", async () => {
    await renderEvidence([
      { citation: directJudgmentCitation, n: 1 },
      { citation: directStatuteCitation, n: 2 },
    ]);

    const list = screen.getByRole("region", { name: en.Research.sources });
    await within(list).findByText("Tariq v. The State");
    await within(list).findByText("Code of Criminal Procedure, 1898");

    expect(list.querySelector('[data-graph-derived="true"]')).toBeNull();

    const buttons = within(list).getAllByRole("button");

    // Non-graph judgment still offers inspectInGraph
    fireEvent.click(buttons[0]);
    const judgmentPanel = await screen.findByRole("dialog");
    expect(
      within(judgmentPanel).queryByRole("region", { name: en.Research.source.graphDerivedTitle }),
    ).toBeNull();
    expect(within(judgmentPanel).queryByRole("note")).toBeNull();
    const inspectLink = await within(judgmentPanel).findByRole("link", {
      name: en.Research.source.inspectInGraph,
    });
    expect(inspectLink.getAttribute("href")).toBe(
      `/precedents?source=${S_JUDGMENT}&label=${encodeURIComponent("Tariq v. The State")}`,
    );

    // Close and open statute citation: neither Graph-derived card nor inspectInGraph link
    fireEvent.click(within(judgmentPanel).getByRole("button", { name: en.Common.close }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    fireEvent.click(buttons[1]);
    const statutePanel = await screen.findByRole("dialog");
    await within(statutePanel).findByText("Code of Criminal Procedure, 1898");
    expect(
      within(statutePanel).queryByRole("link", { name: en.Research.source.inspectInGraph }),
    ).toBeNull();
  });

  it("preserves exact /sources/{id} URL without query params when opts are omitted and uses query params when provided", async () => {
    const seen: SeenRequest[] = [];
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const url = new URL(request.url);
      seen.push({
        method: request.method,
        path: url.pathname.replace("/api/v1", ""),
        search: url.search,
      });
      return json(sources[S_JUDGMENT]);
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.resetModules();

    const { useSource } = await import("@/components/research/queries");

    function Probe({ opts }: { opts?: { chunkId?: string; sectionId?: string; locator?: string } }) {
      const q = useSource(S_JUDGMENT, opts);
      return <div>{q.data?.title ?? "loading"}</div>;
    }

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <Probe />
      </QueryClientProvider>,
    );

    await screen.findByText("Tariq v. The State");
    expect(seen[0]).toEqual({ method: "GET", path: `/sources/${S_JUDGMENT}`, search: "" });

    // Whitespace-only locator also omits query string
    rerender(
      <QueryClientProvider client={client}>
        <Probe opts={{ locator: "   " }} />
      </QueryClientProvider>,
    );
    expect(seen).toHaveLength(1);

    // Non-empty locator triggers a distinct query with ?locator=...
    rerender(
      <QueryClientProvider client={client}>
        <Probe opts={{ locator: "para 4" }} />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(seen).toHaveLength(2));
    expect(seen[1].path).toBe(`/sources/${S_JUDGMENT}`);
    expect(new URLSearchParams(seen[1].search).get("locator")).toBe("para 4");
  });

  it("omits openProvenance when provenanceDocumentId is null and renders Urdu labels cleanly", async () => {
    const noProvCitation: Citation = {
      ...graphCitation,
      graphProvenance: {
        ...graphCitation.graphProvenance!,
        provenanceDocumentId: null,
        humanConfirmed: true,
      },
    };
    await renderEvidence([{ citation: noProvCitation, n: 1 }], "ur");

    const list = screen.getByRole("region", { name: ur.Research.sources });
    await within(list).findByText(ur.Research.source.graphDerived);
    fireEvent.click(within(list).getByRole("button"));

    const panel = await screen.findByRole("dialog");
    const card = within(panel).getByRole("region", { name: ur.Research.source.graphDerivedTitle });
    expect(within(card).queryByRole("link", { name: ur.Research.source.openProvenance })).toBeNull();
    expect(
      within(card).getByRole("link", { name: ur.Research.source.inspectInGraph }),
    ).toBeTruthy();
    expect(within(card).getByText(ur.Research.source.graphYes)).toBeTruthy();
    expect(within(card).getByText(ur.Research.source.graphDisclaimer)).toBeTruthy();
  });
});
