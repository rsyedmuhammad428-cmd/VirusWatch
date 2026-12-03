import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { formatDateTime } from "@/lib/format";
import { freshnessTone, frequencyLabel, latestPeriodLabel } from "@/lib/source-status";

/**
 * Small pill showing the cadence and freshness of surveillance data.
 * Freshness is judged on the newest reporting period, never on download time,
 * and periodic data is never labelled live or real-time.
 */
export function FreshnessBadge({
  cadence,
  lastRetrieval,
  freshness,
  latestPeriodEnd,
  className,
}: {
  cadence?: string | null | undefined;
  lastRetrieval?: string | null | undefined;
  freshness?: string | null | undefined;
  latestPeriodEnd?: string | null | undefined;
  className?: string;
}) {
  const tone = freshnessTone(freshness);
  const cadenceText = cadence
    ? `${cadence.includes(",") ? cadence : frequencyLabel(cadence)} data`
    : null;
  const label =
    freshness && freshness !== "unknown"
      ? [cadenceText, tone.label].filter(Boolean).join(" · ")
      : (cadenceText ??
        (lastRetrieval ? `Checked ${formatDateTime(lastRetrieval)}` : "Freshness unknown"));

  const title = [
    latestPeriodEnd
      ? `Latest reporting period: ${latestPeriodLabel(latestPeriodEnd, cadence)}`
      : null,
    lastRetrieval ? `Last successful fetch: ${formatDateTime(lastRetrieval)}` : null,
    freshness ? tone.description : null,
  ]
    .filter(Boolean)
    .join("\n");

  const classes =
    tone.tone === "positive"
      ? "bg-positive/15 text-positive-foreground border-positive/30"
      : tone.tone === "warning"
        ? "bg-warning/20 text-warning-foreground border-warning/40"
        : tone.tone === "destructive"
          ? "bg-destructive/10 text-destructive border-destructive/30"
          : "bg-muted text-muted-foreground border-border";
  const dot =
    tone.tone === "positive"
      ? "bg-positive"
      : tone.tone === "warning"
        ? "bg-warning"
        : tone.tone === "destructive"
          ? "bg-destructive"
          : "bg-muted-foreground/50";

  return (
    <Badge
      variant="outline"
      className={cn("gap-1.5 border font-medium", classes, className)}
      title={title || undefined}
    >
      <span aria-hidden className={cn("size-1.5 rounded-full", dot)} />
      {label}
    </Badge>
  );
}
