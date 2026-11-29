"use client";

import { Clock3, History } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import type { Schemas } from "@/lib/api";
import { cn } from "@/lib/utils";

type Flag = Schemas["Verification"]["flags"][number];

// Flags that force "needs review" in the trust layer (PRD §7). The rest are informational.
const blocking: ReadonlySet<Flag> = new Set([
  "overruled",
  "repealed",
  "superseded_version",
  "conflict",
]);

/** "Last verified <date>", next to every status (FR-TRUST-5). */
export function LastVerified({ at }: { at: string }) {
  const t = useTranslations("Trust");
  const format = useFormatter();
  return (
    <span className="inline-flex items-center gap-1 text-[11px] font-medium text-muted-foreground">
      <Clock3 className="size-3" aria-hidden />
      {t("lastVerified", { date: format.dateTime(new Date(at), { dateStyle: "medium" }) })}
    </span>
  );
}

export function FlagChips({ flags }: { flags: readonly Flag[] }) {
  const t = useTranslations("Trust.flags");
  if (flags.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-1.5">
      {flags.map((flag) => (
        <li
          key={flag}
          data-flag={flag}
          className={cn(
            "rounded-sm border px-2 py-0.5 text-[10px] font-semibold",
            blocking.has(flag)
              ? "border-warning/20 bg-warning-soft text-warning"
              : "border-border bg-muted text-muted-foreground",
          )}
        >
          {t(flag)}
        </li>
      ))}
    </ul>
  );
}

type Temporal = NonNullable<Schemas["Citation"]["temporal"]>;

/**
 * Honest coverage for a statute citation (PRD §10.4, FR-TEMP-6), from the stored `temporal`
 * block only. A curated section says "Version history available", or "Version as of D" when the
 * answer quoted the version in force on the asked date. Any other section says it is the
 * current text only. Judgments carry no block and show nothing.
 */
export function TemporalBadge({ temporal }: { temporal: Temporal | undefined }) {
  const t = useTranslations("Trust.temporal");
  const format = useFormatter();
  if (!temporal) return null;
  // ISO dates are calendar days: format them in UTC so no timezone moves them a day.
  const day = (d: string) =>
    format.dateTime(new Date(`${d}T00:00:00Z`), { dateStyle: "medium", timeZone: "UTC" });

  if (!temporal.curated) {
    return (
      <p data-temporal="not_curated" className="text-[11px] text-muted-foreground">
        {t("notCurated")}
      </p>
    );
  }
  const label =
    temporal.status === "in_force" && temporal.historical && temporal.asOf
      ? t("versionAsOf", { date: day(temporal.asOf) })
      : t("historyAvailable");
  let note: string | null = null;
  if (temporal.status === "before_coverage" && temporal.coverageFrom) {
    note = t("beforeCoverage", { date: day(temporal.coverageFrom) });
  } else if (temporal.status === "not_in_force") {
    note = temporal.asOf ? t("notInForce", { date: day(temporal.asOf) }) : t("notInForceToday");
  }
  return (
    <div data-temporal={temporal.status} className="space-y-0.5">
      <span className="inline-flex items-center gap-1 rounded-sm border border-info/20 bg-info-soft px-2 py-0.5 text-[10px] font-semibold text-info">
        <History className="size-3" aria-hidden />
        {label}
      </span>
      {note && <p className="text-[11px] text-muted-foreground">{note}</p>}
    </div>
  );
}
