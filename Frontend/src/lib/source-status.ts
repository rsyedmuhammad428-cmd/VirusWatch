/**
 * Display rules for surveillance-source status.
 *
 * Two clocks are shown and never mixed up:
 *  - the reporting clock: the newest period the publisher has released (what "how current is
 *    this data" really means);
 *  - the fetch clock: when VirusWatch last checked the publisher, and when it checks next.
 *
 * Surveillance data here is published periodically (weekly), so nothing is labelled "live" or
 * "real-time".
 */

/** Formats a date-only ISO value (YYYY-MM-DD) without shifting it across time zones. */
export function formatReportingDate(value?: string | null): string {
  if (!value) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

const FREQUENCY_LABELS: Record<string, string> = {
  daily: "Daily",
  weekly: "Weekly",
  monthly: "Monthly",
  irregular: "Irregular",
  static: "Does not update",
};

export function frequencyLabel(frequency?: string | null): string {
  return frequency ? (FREQUENCY_LABELS[frequency] ?? frequency) : "Not verified";
}

/** "Week ending 8 Nov 2026" for weekly sources, "Period ending …" otherwise. */
export function latestPeriodLabel(
  latestPeriodEnd?: string | null,
  frequency?: string | null,
): string {
  if (!latestPeriodEnd) return "No data yet";
  const noun = frequency === "weekly" ? "Week" : "Period";
  return `${noun} ending ${formatReportingDate(latestPeriodEnd)}`;
}

export interface Tone {
  label: string;
  tone: "positive" | "warning" | "destructive" | "muted";
  description: string;
}

export function freshnessTone(freshness?: string | null): Tone {
  switch (freshness) {
    case "fresh":
      return {
        label: "Up to date",
        tone: "positive",
        description: "The newest reporting period is within the publisher's usual release lag.",
      };
    case "delayed":
      return {
        label: "Delayed",
        tone: "warning",
        description: "The newest reporting period is older than the publisher usually allows.",
      };
    case "stale":
      return {
        label: "Stale",
        tone: "destructive",
        description: "No new reporting period for well over the publisher's usual cadence.",
      };
    case "no_data":
      return { label: "No data", tone: "muted", description: "Nothing has been ingested yet." };
    case "static":
      return {
        label: "Fixed dataset",
        tone: "muted",
        description: "A one-off dataset that is not expected to update.",
      };
    default:
      return {
        label: "Freshness unknown",
        tone: "muted",
        description: "The publisher's cadence has not been verified.",
      };
  }
}

const ACQUISITION_LABELS: Record<string, { label: string; description: string }> = {
  automatic: {
    label: "Fetched automatically",
    description: "VirusWatch downloads this source from the publisher on a schedule.",
  },
  manual_upload: {
    label: "Manual upload",
    description:
      "The publisher offers no endpoint VirusWatch can download from; files are added by a person.",
  },
  not_connected: {
    label: "Not connected",
    description: "No connector has been built for this source yet.",
  },
  static: {
    label: "Fixed dataset",
    description: "Loaded once; the dataset itself does not update.",
  },
};

export function acquisitionLabel(acquisition?: string | null): {
  label: string;
  description: string;
} {
  return ACQUISITION_LABELS[acquisition ?? ""] ?? ACQUISITION_LABELS["not_connected"]!;
}

/** "every 12 h", "every 30 min", "every 2 d". */
export function formatInterval(minutes?: number | null): string {
  if (!minutes || minutes <= 0) return "—";
  if (minutes % 1440 === 0) return `every ${minutes / 1440} d`;
  if (minutes % 60 === 0) return `every ${minutes / 60} h`;
  return `every ${minutes} min`;
}

/** Human description of when the next automatic check happens. */
export function nextCheckText(
  source: {
    acquisition?: string | null;
    auto_fetch?: boolean | null;
    enabled?: boolean | null;
    next_scheduled_fetch?: string | null;
    next_fetch_overdue?: boolean | null;
  },
  now: Date = new Date(),
): string {
  if (source.acquisition === "manual_upload") return "Not scheduled (manual upload)";
  if (source.acquisition === "not_connected") return "Not scheduled (no connector)";
  if (source.acquisition === "static") return "Not scheduled (fixed dataset)";
  if (!source.auto_fetch) return "Automatic checks paused";
  if (!source.next_scheduled_fetch) return "Due now";
  if (source.next_fetch_overdue) return "Overdue: the scheduler may not be running";
  const due = new Date(source.next_scheduled_fetch);
  if (Number.isNaN(due.getTime())) return "—";
  const minutes = Math.round((due.getTime() - now.getTime()) / 60_000);
  if (minutes <= 0) return "Due now";
  if (minutes < 60) return `In ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `In ${hours} h`;
  return `In ${Math.round(hours / 24)} d`;
}

const RUN_STATUS_LABELS: Record<string, string> = {
  succeeded: "New data ingested",
  partial: "Ingested (some rows rejected)",
  skipped_unchanged: "No new data from publisher",
  failed: "Fetch failed",
  running: "Fetching now",
};

export function runStatusLabel(status?: string | null): string {
  return status ? (RUN_STATUS_LABELS[status] ?? status) : "Never fetched";
}
