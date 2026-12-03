import { useEffect, useState, type ReactNode } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { CalendarClock, ExternalLink, Info, Loader2, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { AppLayout } from "@/components/app-layout";
import {
  BackendStateCard,
  EmptyState,
  ErrorState,
  TableSkeleton,
  UnavailableSection,
} from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useBackendQuery, useBackendStatus } from "@/lib/api/hooks";
import { api } from "@/lib/api/endpoints";
import { formatDateTime, formatNumber, relativeTime } from "@/lib/format";
import {
  acquisitionLabel,
  formatInterval,
  freshnessTone,
  frequencyLabel,
  latestPeriodLabel,
  nextCheckText,
  runStatusLabel,
  type Tone,
} from "@/lib/source-status";
import { useAdminRole } from "@/lib/use-admin-role";
import type { DataSource } from "@/lib/api/types";

export const Route = createFileRoute("/_authenticated/data-sources")({
  head: () => ({
    meta: [
      { title: "Data Sources — VirusWatch" },
      {
        name: "description",
        content:
          "Connected surveillance sources, their reporting frequency, latest reporting period and fetch status.",
      },
      { property: "og:title", content: "Data Sources — VirusWatch" },
      {
        property: "og:description",
        content:
          "Connected surveillance sources, their reporting frequency, latest reporting period and fetch status.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: DataSourcesPage,
});

/** While a manual refresh runs in the background, re-read status this often (ms). */
const REFRESH_POLL_MS = 5_000;
const REFRESH_POLL_LIMIT_MS = 3 * 60_000;

function DataSourcesPage() {
  const { status, baseUrl, recheck } = useBackendStatus();
  const ready = status === "ready";
  const isAdmin = useAdminRole();
  const sources = useBackendQuery(["sources"], (signal) => api.getSources(signal), status);
  const [pending, setPending] = useState<{ slug: string; since: number } | null>(null);
  const refetchSources = sources.refetch;

  // Poll until a fetch attempt newer than the click shows up (or give up after a few minutes).
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => void refetchSources(), REFRESH_POLL_MS);
    const stop = window.setTimeout(() => setPending(null), REFRESH_POLL_LIMIT_MS);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(stop);
    };
  }, [pending, refetchSources]);

  useEffect(() => {
    if (!pending || !sources.data) return;
    const source = sources.data.find((s) => (s.slug ?? s.id) === pending.slug);
    const attempted = source?.last_attempted_ingestion
      ? Date.parse(source.last_attempted_ingestion)
      : 0;
    if (attempted >= pending.since - 5_000 && source?.last_run_status !== "running") {
      setPending(null);
      toast(`${source?.name ?? pending.slug}: ${runStatusLabel(source?.last_run_status)}`);
    }
  }, [pending, sources.data]);

  async function refresh(source: DataSource) {
    const slug = source.slug ?? source.id;
    try {
      const accepted = await api.refreshSource(slug);
      toast(accepted.message);
      setPending({ slug, since: Date.now() });
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not start the refresh.");
    }
  }

  return (
    <AppLayout>
      <div className="space-y-5">
        <BackendStateCard status={status} baseUrl={baseUrl} onRetry={recheck} />

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Surveillance sources</CardTitle>
            <CardDescription>
              Each publisher releases data on its own schedule, so VirusWatch shows the latest
              reporting period each source has released and when it was last checked. Surveillance
              data is published periodically; it is not a live feed.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!ready ? (
              <UnavailableSection title="Source registry" endpoint="/api/sources" />
            ) : sources.isPending ? (
              <TableSkeleton rows={4} />
            ) : sources.isError ? (
              <ErrorState description={sources.error.message} onRetry={() => sources.refetch()} />
            ) : sources.data.length === 0 ? (
              <EmptyState
                title="No sources registered"
                description="The backend has not returned any surveillance sources."
              />
            ) : (
              sources.data.map((source) => (
                <SourceCard
                  key={source.id}
                  source={source}
                  canRefresh={isAdmin}
                  refreshing={pending?.slug === (source.slug ?? source.id)}
                  onRefresh={() => void refresh(source)}
                />
              ))
            )}
          </CardContent>
        </Card>

        <HowUpdatesWork />
      </div>
    </AppLayout>
  );
}

const TONE_CLASSES: Record<Tone["tone"], string> = {
  positive: "border-positive/30 bg-positive/10 text-positive-foreground",
  warning: "border-warning/40 bg-warning/10 text-warning-foreground",
  destructive: "border-destructive/30 bg-destructive/10 text-destructive",
  muted: "border-border bg-muted text-muted-foreground",
};

function SourceCard({
  source,
  canRefresh,
  refreshing,
  onRefresh,
}: {
  source: DataSource;
  canRefresh: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const freshness = freshnessTone(source.freshness_status);
  const acquisition = acquisitionLabel(source.acquisition);
  const refreshable = source.acquisition === "automatic" || source.acquisition === "manual_upload";
  const failures = source.consecutive_failures ?? 0;
  const coverage = [
    ...(source.supported_geographies ?? []),
    ...(source.supported_indicators ?? []),
  ];

  return (
    <div className="rounded-xl border border-border bg-background p-4">
      <div className="flex flex-wrap items-center gap-2">
        <p className="font-medium text-foreground">{source.name}</p>
        {source.organization ? (
          <span className="text-sm text-muted-foreground">· {source.organization}</span>
        ) : null}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {source.access_level === "restricted" ? (
            <Badge
              variant="outline"
              className={TONE_CLASSES.warning}
              title="Observations are visible to administrators only and are excluded from public charts, exports and AI answers until redistribution permission is confirmed."
            >
              Restricted: permission pending
            </Badge>
          ) : null}
          <Badge
            variant="outline"
            className="border-border text-muted-foreground"
            title={acquisition.description}
          >
            {acquisition.label}
          </Badge>
          <Badge
            variant="outline"
            className={TONE_CLASSES[freshness.tone]}
            title={freshness.description}
          >
            {freshness.label}
          </Badge>
        </div>
      </div>
      {source.url ? (
        <a
          href={source.url}
          target="_blank"
          rel="noreferrer noopener"
          className="mt-1 inline-flex max-w-full items-center gap-1 break-all text-xs text-primary underline-offset-4 hover:underline"
        >
          {source.url}
          <ExternalLink className="size-3 shrink-0" />
        </a>
      ) : null}

      <div className="mt-3 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
        <Field
          label="Latest reporting period"
          hint="The newest period the publisher has released, not today's date."
        >
          <span className="font-medium">
            {latestPeriodLabel(source.latest_reporting_period_end, source.reporting_frequency)}
          </span>
        </Field>
        <Field label="Publisher releases data">{frequencyLabel(source.reporting_frequency)}</Field>
        <Field label="Records held">
          <span className="tnum">{formatNumber(source.record_count)}</span>
        </Field>
        <Field label="Last successful fetch">
          <span className="tnum" title={formatDateTime(source.last_successful_ingestion)}>
            {source.last_successful_ingestion
              ? `${relativeTime(source.last_successful_ingestion)} · ${formatDateTime(source.last_successful_ingestion)}`
              : "Never"}
          </span>
        </Field>
        <Field label="Last check">
          <span className="tnum" title={formatDateTime(source.last_attempted_ingestion)}>
            {source.last_attempted_ingestion
              ? relativeTime(source.last_attempted_ingestion)
              : "Never"}
          </span>
          {source.last_attempted_ingestion ? (
            <span className="text-muted-foreground">
              {" "}
              · {runStatusLabel(source.last_run_status)}
            </span>
          ) : null}
        </Field>
        <Field label="Next automatic check">
          <span className={source.next_fetch_overdue ? "text-warning-foreground" : undefined}>
            {nextCheckText(source)}
          </span>
          {source.auto_fetch && source.fetch_interval_minutes ? (
            <span className="text-muted-foreground">
              {" "}
              · {formatInterval(source.fetch_interval_minutes)}
            </span>
          ) : null}
        </Field>
      </div>

      {coverage.length ? (
        <p className="mt-3 text-xs text-muted-foreground">
          Coverage in stored data: {coverage.join(", ")}
        </p>
      ) : null}

      {failures > 0 ? (
        <p className="mt-3 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning-foreground">
          The last {failures === 1 ? "fetch" : `${failures} fetches`} failed (for example the
          publisher was unreachable or rate-limited). Previously ingested data is unchanged
          {source.auto_fetch
            ? " and VirusWatch retries automatically with increasing delays."
            : "."}
        </p>
      ) : null}

      {source.acquisition === "manual_upload" ? (
        <p className="mt-3 text-xs text-muted-foreground">
          This publisher offers no endpoint VirusWatch can download from, so new files must be added
          by a person. Data is only as current as the last upload.
        </p>
      ) : null}

      {canRefresh && refreshable ? (
        <div className="mt-3 flex justify-end">
          <Button variant="outline" size="sm" onClick={onRefresh} disabled={refreshing}>
            {refreshing ? <Loader2 className="animate-spin" /> : <RefreshCw />}
            {refreshing
              ? "Refreshing…"
              : source.acquisition === "automatic"
                ? "Fetch latest now"
                : "Re-read uploaded files"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground" title={hint}>
        {label}
      </p>
      <p>{children}</p>
    </div>
  );
}

function HowUpdatesWork() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <CalendarClock className="size-4 text-primary" />
          How updates work
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm text-muted-foreground">
        <p>
          Sources marked <span className="font-medium text-foreground">Fetched automatically</span>{" "}
          are checked on a schedule. If the publisher has released nothing new, the check is
          recorded and nothing changes. New or corrected values are merged into existing records,
          never duplicated.
        </p>
        <p>
          <span className="font-medium text-foreground">Up to date</span> means the newest reporting
          period is within the publisher's usual release lag. It is judged on the reporting period,
          not on when VirusWatch last downloaded the data.
        </p>
        <p className="flex items-start gap-1.5 text-xs">
          <Info className="mt-0.5 size-3.5 shrink-0" />
          Weekly surveillance is typically published one to two weeks after the week ends, so the
          latest reporting period is normally earlier than today.
        </p>
      </CardContent>
    </Card>
  );
}
