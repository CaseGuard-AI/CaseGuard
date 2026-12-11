"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink, Info } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { unwrap } from "@/lib/api-query";
import { dirOf, langOf } from "@/lib/language";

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

const SECTION_LABEL_PATTERN =
  /(?:^|\b)(?:sections?|secs?\.?|ss?\.?|art(?:icle)?s?\.?|u\/s\.?)\s*([0-9]+(?:-[A-Za-z0-9]+|[A-Za-z](?![a-z]))?)/i;
const BARE_SECTION_PATTERN = /^\s*([0-9]+(?:-[A-Za-z0-9]+|[A-Za-z](?![a-z]))?)\s*$/;

/**
 * Extracts a normalized section number (e.g. `"497"`, `"337-F"`, `"199"`) from labels like
 * `"s.497 CrPC"`, `"s. 337-F PPC"`, or `"Art. 199 Constitution"` when `entityType === "section"`.
 */
export function deriveSectionId(
  entityType: string | undefined,
  label: string,
): string | undefined {
  if (entityType !== "section") return undefined;
  const trimmed = label.trim();
  if (!trimmed) return undefined;
  const matched = SECTION_LABEL_PATTERN.exec(trimmed) ?? BARE_SECTION_PATTERN.exec(trimmed);
  if (!matched?.[1]) return undefined;
  return matched[1].toUpperCase();
}

export interface SourceViewerProps {
  sourceId: string;
  label?: string;
  entityType?: string;
  sectionId?: string;
  locator?: string;
  chunkId?: string;
  onBack?: () => void;
  backLabel?: string;
}

export function SourceViewer({
  sourceId,
  label,
  entityType,
  sectionId,
  locator,
  chunkId,
  onBack,
  backLabel,
}: SourceViewerProps) {
  const t = useTranslations("Precedents");
  const format = useFormatter();

  const resolvedSectionId = sectionId ?? (label ? deriveSectionId(entityType, label) : undefined);
  const query =
    chunkId || resolvedSectionId || locator
      ? {
          ...(chunkId ? { chunkId } : {}),
          ...(resolvedSectionId ? { sectionId: resolvedSectionId } : {}),
          ...(locator ? { locator } : {}),
        }
      : undefined;

  const source = useQuery({
    queryKey: ["source", sourceId, query ?? null],
    queryFn: () =>
      unwrap(
        api.GET("/sources/{sourceId}", {
          params: {
            path: { sourceId },
            ...(query ? { query } : {}),
          },
        }),
      ),
    staleTime: Infinity,
    retry: false,
  });

  const data = source.data;
  const official = safeUrl(data?.officialUrl);
  const hasExactPassage = Boolean(data && data.exactPassageFound !== false && data.excerpt);

  return (
    <div className="space-y-4">
      {onBack && (
        <Button type="button" variant="outline" size="sm" onClick={onBack}>
          <ArrowLeft className="size-3.5 rtl:rotate-180" aria-hidden />
          {backLabel ?? t("source.back")}
        </Button>
      )}

      {source.isPending && (
        <p role="status" className="text-xs text-muted-foreground">
          {t("source.loading")}
        </p>
      )}

      {source.isError && (
        <p role="alert" className="text-xs text-muted-foreground">
          {t("source.unavailable")}
        </p>
      )}

      {data && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-sm border bg-muted px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">
              <span>{t("source.kindLabel")}:</span>
              <span className="text-foreground">{t(`source.kind.${data.kind}`)}</span>
            </span>
          </div>

          <p
            className="text-sm font-semibold"
            lang={langOf(data.language)}
            dir={dirOf(data.language)}
          >
            {data.title}
          </p>

          {(data.thirdParty || data.headnoteOnly) && (
            <p className="text-xs font-semibold text-warning" role="note">
              {[data.thirdParty && t("source.thirdParty"), data.headnoteOnly && t("source.headnoteOnly")]
                .filter(Boolean)
                .join(" · ")}
            </p>
          )}

          <dl className="grid grid-cols-2 gap-4 border-t pt-4 text-xs">
            <Detail label={t("source.citation")}>
              {data.citation && <span dir="ltr">{data.citation}</span>}
            </Detail>
            <Detail label={t("source.court")}>{data.court}</Detail>
            <Detail label={t("source.decidedOn")}>
              {data.decidedOn &&
                format.dateTime(new Date(data.decidedOn), {
                  dateStyle: "medium",
                  timeZone: "UTC",
                })}
            </Detail>
            <Detail label={t("source.tier")}>
              {data.sourceTier && t("source.tierValue", { tier: data.sourceTier })}
            </Detail>
            <Detail label={t("source.retrievedAt")}>
              {data.retrievedAt &&
                format.dateTime(new Date(data.retrievedAt), {
                  dateStyle: "medium",
                  timeZone: "UTC",
                })}
            </Detail>
          </dl>

          {hasExactPassage ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase text-muted-foreground">
                  {t("source.excerpt")}
                </h3>
                {data.matchedLocator && (
                  <span className="text-[11px] font-medium text-muted-foreground" dir="auto">
                    {t("source.matchedLocator", { locator: data.matchedLocator })}
                  </span>
                )}
              </div>
              <blockquote
                lang={langOf(data.language)}
                dir={dirOf(data.language)}
                className="rounded-sm border border-s-2 border-s-primary bg-muted/50 p-3 text-sm leading-6 whitespace-pre-line"
              >
                {data.excerpt}
              </blockquote>
            </div>
          ) : (
            <div
              role="note"
              className="flex items-start gap-2 rounded-sm border border-info/20 bg-info-soft p-3 text-xs text-info"
            >
              <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span>{t("source.exactPassageUnavailable")}</span>
            </div>
          )}

          {official && (
            <div>
              <Button asChild variant="outline" size="sm">
                <a href={official} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden />
                  {t("source.official")}
                </a>
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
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
