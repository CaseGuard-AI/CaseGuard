"use client";

import { ExternalLink, GitBranch, Info, Network } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { TrustBadge } from "@/components/trust-badge";
import { Link } from "@/i18n/navigation";
import { dirOf, langOf } from "@/lib/language";
import { useCitation, useSource, type GraphProvenance } from "./queries";
import type { Numbered } from "./sources-list";
import { FlagChips, LastVerified, TemporalBadge } from "./trust-details";

function graphExplorerHref(sourceId: string, label: string): string {
  return `/precedents?source=${encodeURIComponent(sourceId)}&label=${encodeURIComponent(label)}`;
}

/** Only a web URL may become a link, so a `javascript:` value from upstream can never run. */
export function safeUrl(url: string | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

export function SourcePanel({ item, onClose }: { item: Numbered | null; onClose: () => void }) {
  const t = useTranslations("Research.source");
  const tCommon = useTranslations("Common");
  return (
    <Sheet open={item !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        side="end"
        closeLabel={tCommon("close")}
        className="w-full overflow-y-auto sm:max-w-lg"
      >
        <SheetHeader>
          <SheetTitle>
            {t("title")}
            {item && <span className="text-muted-foreground"> [{item.n}]</span>}
          </SheetTitle>
          <SheetDescription>{t("description")}</SheetDescription>
        </SheetHeader>
        {item && <PanelBody item={item} />}
      </SheetContent>
    </Sheet>
  );
}

function PanelBody({ item }: { item: Numbered }) {
  const t = useTranslations("Research.source");
  const format = useFormatter();
  const citation = useCitation(item.citation).data;
  const { verification } = citation;
  const source = useSource(
    citation.sourceId,
    citation.locator ? { locator: citation.locator } : undefined,
  );
  const official = safeUrl(source.data?.officialUrl);
  const provenance = citation.graphProvenance;
  const isGraphDerived = provenance?.graphDerived === true;
  const inspectHref = graphExplorerHref(
    citation.sourceId,
    source.data?.title ?? citation.locator ?? citation.claim,
  );

  return (
    <div className="space-y-6 px-4 pb-6">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <TrustBadge status={verification.status} />
          <LastVerified at={verification.lastVerifiedAt} />
        </div>
        <FlagChips flags={verification.flags} />
        <TemporalBadge temporal={citation.temporal} />
      </div>

      <div>
        <h3 className="text-xs text-muted-foreground">{t("claim")}</h3>
        <p className="mt-1 text-sm leading-6" dir="auto">
          {citation.claim}
        </p>
      </div>

      {citation.quote && (
        <div>
          <h3 className="text-sm font-bold">{t("quote")}</h3>
          <blockquote
            lang={langOf(citation.quoteLanguage)}
            dir={dirOf(citation.quoteLanguage)}
            className="mt-3 border-s-2 border-primary bg-muted/60 p-4 text-sm leading-6 whitespace-pre-line"
          >
            {citation.quote}
          </blockquote>
        </div>
      )}

      {isGraphDerived && provenance && (
        <GraphProvenanceCard provenance={provenance} inspectHref={inspectHref} />
      )}

      {source.isPending && <p className="text-xs text-muted-foreground">{t("loading")}</p>}
      {source.isError && <p className="text-xs text-muted-foreground">{t("unavailable")}</p>}
      {source.data && (
        <>
          <dl className="grid grid-cols-2 gap-5 border-t pt-6 text-xs">
            <Detail label={t("kindLabel")}>{t(`kind.${source.data.kind}`)}</Detail>
            <Detail label={t("citation")}>
              <span dir="ltr">{source.data.citation ?? citation.locator}</span>
            </Detail>
            {source.data.citation && citation.locator && (
              <Detail label={t("locator")}>
                <span dir="ltr">{citation.locator}</span>
              </Detail>
            )}
            <Detail label={t("court")}>{source.data.court}</Detail>
            <Detail label={t("decidedOn")}>
              {source.data.decidedOn &&
                format.dateTime(new Date(source.data.decidedOn), {
                  dateStyle: "medium",
                  timeZone: "UTC",
                })}
            </Detail>
            <Detail label={t("tier")}>
              {source.data.sourceTier && t("tierValue", { tier: source.data.sourceTier })}
            </Detail>
          </dl>
          <p
            className="text-sm font-semibold"
            lang={langOf(source.data.language)}
            dir={dirOf(source.data.language)}
          >
            {source.data.title}
          </p>
          {(source.data.thirdParty || source.data.headnoteOnly) && (
            <p className="text-xs font-semibold text-warning">
              {[
                source.data.thirdParty && t("thirdParty"),
                source.data.headnoteOnly && t("headnoteOnly"),
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          )}
          {source.data.exactPassageFound === false && (
            <div
              role="note"
              className="flex gap-2.5 rounded-sm border border-info/20 bg-info-soft p-3 text-xs text-foreground/80"
            >
              <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden />
              <p>{t("exactPassageUnavailable")}</p>
            </div>
          )}
          {source.data.excerpt && (
            <div>
              <h3 className="text-sm font-bold">{t("excerpt")}</h3>
              <p
                lang={langOf(source.data.language)}
                dir={dirOf(source.data.language)}
                className="mt-3 rounded-sm border p-4 text-sm leading-6 whitespace-pre-line text-muted-foreground"
              >
                {source.data.excerpt}
              </p>
            </div>
          )}
          {(official || (!isGraphDerived && source.data.kind === "judgment")) && (
            <div className="flex flex-wrap gap-2">
              {official && (
                <Button asChild>
                  <a href={official} target="_blank" rel="noopener noreferrer">
                    <ExternalLink aria-hidden />
                    {t("openOfficial")}
                  </a>
                </Button>
              )}
              {!isGraphDerived && source.data.kind === "judgment" && (
                <Button variant="outline" asChild>
                  <Link href={inspectHref}>
                    <Network aria-hidden />
                    {t("inspectInGraph")}
                  </Link>
                </Button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function GraphProvenanceCard({
  provenance,
  inspectHref,
}: {
  provenance: GraphProvenance;
  inspectHref: string;
}) {
  const t = useTranslations("Research.source");
  const tEdge = useTranslations("Precedents.edgeTypes");
  const tGraph = useTranslations("Precedents.graph");
  const tMethods = useTranslations("Precedents.relationships.methods");
  const format = useFormatter();

  const directionLabel =
    provenance.direction === "outgoing"
      ? tGraph("directionOutgoing")
      : tGraph("directionIncoming");

  return (
    <section
      aria-label={t("graphDerivedTitle")}
      data-graph-provenance="true"
      data-edge={provenance.edgeType}
      className="space-y-3 rounded-md border border-border bg-muted/40 p-4 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 font-bold text-foreground">
          <GitBranch className="size-3.5 text-muted-foreground" aria-hidden />
          {t("graphDerivedTitle")}
        </h3>
        <TrustBadge status={provenance.verificationStatus} />
      </div>

      <p className="text-foreground/80">
        {t("graphDerivedVia", {
          edge: tEdge(provenance.edgeType),
          direction: directionLabel,
        })}
      </p>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
        <span>{t("graphDepth", { depth: provenance.depth })}</span>
        {provenance.targetEntityLabel && (
          <bdi className="font-medium text-foreground">{provenance.targetEntityLabel}</bdi>
        )}
      </div>

      <dl className="grid grid-cols-3 gap-3 border-t pt-3 text-[11px]">
        <div>
          <dt className="text-muted-foreground">{t("graphMethod")}</dt>
          <dd className="mt-0.5 font-semibold" data-method={provenance.extractionMethod}>
            {tMethods(provenance.extractionMethod)}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{t("graphConfidence")}</dt>
          <dd className="mt-0.5 font-semibold">
            {format.number(provenance.confidence, { style: "percent" })}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{t("graphConfirmed")}</dt>
          <dd className="mt-0.5 font-semibold">
            {provenance.humanConfirmed ? t("graphYes") : t("graphNo")}
          </dd>
        </div>
      </dl>

      <p className="rounded-sm border bg-background px-3 py-2 text-[11px] leading-5 text-muted-foreground">
        {t("graphDisclaimer")}
      </p>

      <div className="flex flex-wrap gap-2">
        {provenance.provenanceDocumentId && (
          <Button variant="outline" size="sm" asChild>
            <Link
              href={`/precedents?source=${encodeURIComponent(provenance.provenanceDocumentId)}`}
            >
              {t("openProvenance")}
            </Link>
          </Button>
        )}
        <Button variant="outline" size="sm" asChild>
          <Link href={inspectHref}>
            <Network aria-hidden />
            {t("inspectInGraph")}
          </Link>
        </Button>
      </div>
    </section>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  if (!children) return null;
  return (
    <div>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="mt-1 font-semibold">{children}</dd>
    </div>
  );
}
