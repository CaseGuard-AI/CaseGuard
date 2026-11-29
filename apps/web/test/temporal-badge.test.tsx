import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it } from "vitest";
import { TemporalBadge } from "@/components/research/trust-details";
import type { Schemas } from "@/lib/api";
import en from "../messages/en.json";
import ur from "../messages/ur.json";

type Temporal = NonNullable<Schemas["Citation"]["temporal"]>;

const base: Temporal = {
  status: "in_force",
  curated: true,
  historical: false,
  amendmentsSince: [],
  message: "FWA s. 3 as of 2026-11-29: version from 2012-03-15, in force",
};

function renderIn(temporal: Temporal | undefined, locale: "en" | "ur" = "en") {
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "en" ? en : ur} timeZone="UTC">
      <TemporalBadge temporal={temporal} />
    </NextIntlClientProvider>,
  );
}

afterEach(cleanup);

describe("TemporalBadge (PRD §10.4)", () => {
  it("shows nothing for a citation without a block (judgments)", () => {
    const { container } = renderIn(undefined);
    expect(container.textContent).toBe("");
  });

  it("marks a curated section as having a version history", () => {
    renderIn(base);
    expect(screen.getByText("Version history available")).toBeTruthy();
  });

  it("names the date when the answer quoted a historical version", () => {
    renderIn({
      ...base,
      historical: true,
      asOf: "2003-01-01",
      validFrom: "2001-07-01",
      validTo: "2005-01-01",
    });
    expect(screen.getByText("Version as of Jan 1, 2003")).toBeTruthy();
  });

  it("never calls current text a dated version (FR-TEMP-6)", () => {
    renderIn({ ...base, historical: false, asOf: "2020-01-01" });
    expect(screen.queryByText(/Version as of/)).toBeNull();
    expect(screen.getByText("Version history available")).toBeTruthy();
  });

  it("says a section without a recorded history is the current text only", () => {
    renderIn({ ...base, status: "not_curated", curated: false, asOf: "2019-01-01" });
    const note = screen.getByText("Current text only; historical versions not recorded");
    expect(note.dataset.temporal).toBe("not_curated");
  });

  it("is honest before the recorded history and after a repeal", () => {
    renderIn({
      ...base,
      status: "before_coverage",
      asOf: "1999-01-01",
      coverageFrom: "2001-07-01",
    });
    expect(
      screen.getByText("No version is recorded before Jul 1, 2001; the current text is shown"),
    ).toBeTruthy();
    cleanup();
    renderIn({ ...base, status: "not_in_force", asOf: "2019-01-01" });
    expect(screen.getByText("Not in force on Jan 1, 2019; the current text is shown")).toBeTruthy();
  });

  it("renders in Urdu", () => {
    renderIn({ ...base, status: "not_curated", curated: false }, "ur");
    expect(screen.getByText("صرف موجودہ متن؛ پرانے نسخے ریکارڈ نہیں")).toBeTruthy();
  });
});
