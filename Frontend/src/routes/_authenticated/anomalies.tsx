import { createFileRoute } from "@tanstack/react-router";
import { AlertTriangle, Info } from "lucide-react";

import { AppLayout } from "@/components/app-layout";
import { CompletenessPanel, HeatmapPanel } from "@/components/trends-panels";
import { SurveillanceLineChart } from "@/components/charts";
import {
  BackendStateCard,
  EmptyState,
  ErrorState,
  TableSkeleton,
} from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useBackendQuery, useBackendStatus } from "@/lib/api/hooks";
import { api } from "@/lib/api/endpoints";
import { formatPeriod, formatValueWithUnit, relativeTime } from "@/lib/format";
import type { Anomaly } from "@/lib/api/types";

export const Route = createFileRoute("/_authenticated/anomalies")({
  head: () => ({
    meta: [
      { title: "Trends & Anomalies — VirusWatch" },
      { name: "description", content: "Backend-generated statistical anomalies with methodology, baselines and limitations." },
      { property: "og:title", content: "Trends & Anomalies — VirusWatch" },
      { property: "og:description", content: "Backend-generated statistical anomalies with methodology, baselines and limitations." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: AnomaliesPage,
});

function AnomaliesPage() {
  const { status, baseUrl, recheck } = useBackendStatus();
  const ready = status === "ready";
  const anomalies = useBackendQuery(["anomalies"], (signal) => api.getAnomalies(signal), status);
  const catalog = useBackendQuery(["series", {}], (signal) => api.listSeries({}, signal), status);

  return (
    <AppLayout>
      <div className="space-y-5">
        <BackendStateCard status={status} baseUrl={baseUrl} onRetry={recheck} />

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Statistical anomalies</CardTitle>
            <CardDescription>
              Unusual changes detected by the backend's documented methods. A validated anomaly
              is not an officially confirmed outbreak.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!ready ? (
              <TableSkeleton rows={3} />
            ) : anomalies.isPending ? (
              <TableSkeleton rows={3} />
            ) : anomalies.isError ? (
              <ErrorState description={anomalies.error.message} onRetry={() => anomalies.refetch()} />
            ) : anomalies.data.length === 0 ? (
              <EmptyState
                title="No anomalies detected"
                description="The backend has not reported any validated statistical anomalies."
              />
            ) : (
              anomalies.data.map((anomaly) => <AnomalyCard key={anomaly.id} anomaly={anomaly} />)
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Trends heatmap and like-for-like comparison</CardTitle>
            <CardDescription>
              Every disease or pathogen of one source, geography, indicator, stream and unit, week by
              week. Incompatible indicators are never placed on the same grid.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {!ready ? (
              <TableSkeleton rows={4} />
            ) : catalog.isPending ? (
              <TableSkeleton rows={4} />
            ) : catalog.isError ? (
              <ErrorState description={catalog.error.message} onRetry={() => catalog.refetch()} />
            ) : (
              <HeatmapPanel status={status} catalog={catalog.data} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Reporting completeness</CardTitle>
            <CardDescription>
              Weeks with a value, weeks stored as missing, and expected weeks not stored at all —
              plus, where the source records it, which provinces reported each week.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {!ready || catalog.isPending ? (
              <TableSkeleton rows={4} />
            ) : catalog.isError ? (
              <ErrorState description={catalog.error.message} onRetry={() => catalog.refetch()} />
            ) : (
              <CompletenessPanel status={status} catalog={catalog.data} />
            )}
          </CardContent>
        </Card>

        <p className="flex items-start gap-2 rounded-lg border border-border bg-muted/40 p-4 text-xs leading-relaxed text-muted-foreground">
          <Info className="mt-0.5 size-4 shrink-0" />
          Labels such as "Unusual increase detected" describe a statistical finding. "Outbreak
          confirmed" is used only when an authoritative source explicitly confirms an outbreak.
          No risk scores or predictions are generated in the interface — only results the backend
          documents and returns.
        </p>
      </div>
    </AppLayout>
  );
}

function AnomalyCard({ anomaly }: { anomaly: Anomaly }) {
  const isIncrease = anomaly.direction === "increase";
  return (
    <div className="rounded-xl border border-border bg-background p-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge
          variant="outline"
          className={
            isIncrease
              ? "border-destructive/40 bg-destructive/10 text-destructive"
              : "border-border bg-muted text-muted-foreground"
          }
        >
          <AlertTriangle className="size-3" />
          {isIncrease
            ? "Unusual increase detected"
            : anomaly.direction === "decrease"
              ? "Unusual decrease detected"
              : "Unusual change detected"}
        </Badge>
        {anomaly.status ? <Badge variant="secondary">{anomaly.status}</Badge> : null}
        <span className="text-xs text-muted-foreground">{relativeTime(anomaly.created_at)}</span>
      </div>

      <p className="mt-2.5 font-display text-base font-semibold text-foreground">
        {anomaly.disease_name ?? "Unknown disease"} — {anomaly.geography_name ?? "Unknown region"}
      </p>
      <p className="text-sm text-muted-foreground">
        {formatPeriod(anomaly.period_start, anomaly.period_end)}
        {anomaly.indicator ? ` · ${anomaly.indicator}` : ""}
      </p>

      <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-xs text-muted-foreground">Observed value</dt>
          <dd className="tnum font-medium">{formatValueWithUnit(anomaly.observed_value, anomaly.unit)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Baseline</dt>
          <dd className="tnum font-medium">{formatValueWithUnit(anomaly.baseline_value, anomaly.unit)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Magnitude / direction</dt>
          <dd className="tnum font-medium">
            {anomaly.magnitude ?? "—"} {anomaly.direction ?? ""}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Detection method</dt>
          <dd className="font-medium">
            {anomaly.detection_method ?? "—"}
            {anomaly.threshold ? ` · threshold ${anomaly.threshold}` : ""}
          </dd>
        </div>
      </dl>

      {anomaly.detection_methods && anomaly.detection_methods.length > 1 ? (
        <div className="mt-4 overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-xs">
            <thead className="bg-muted/50 text-muted-foreground">
              <tr>
                <th className="px-2 py-1.5 text-left font-medium">Detection method</th>
                <th className="px-2 py-1.5 text-left font-medium">Status</th>
                <th className="px-2 py-1.5 text-left font-medium">Period</th>
                <th className="px-2 py-1.5 text-right font-medium">Observed</th>
                <th className="px-2 py-1.5 text-right font-medium">Baseline</th>
                <th className="px-2 py-1.5 text-right font-medium">Score / threshold</th>
              </tr>
            </thead>
            <tbody>
              {anomaly.detection_methods.map((m) => (
                <tr key={m.method} className="border-t border-border">
                  <td className="px-2 py-1.5">{m.method}</td>
                  <td className="px-2 py-1.5">{m.status}</td>
                  <td className="tnum px-2 py-1.5">{formatPeriod(m.period_start, m.period_end)}</td>
                  <td className="tnum px-2 py-1.5 text-right">{formatValueWithUnit(m.observed_value, anomaly.unit)}</td>
                  <td className="tnum px-2 py-1.5 text-right">{formatValueWithUnit(m.baseline_value, anomaly.unit)}</td>
                  <td className="tnum px-2 py-1.5 text-right">
                    {m.score ?? "—"} / {m.threshold ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="px-2 py-1.5 text-[11px] text-muted-foreground">
            The same series was flagged by {anomaly.detection_methods.length} methods; it is one finding, shown once.
          </p>
        </div>
      ) : null}

      {anomaly.history && anomaly.history.length > 0 ? (
        <div className="mt-4 rounded-lg border border-border bg-card p-3">
          <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Supporting history — last 26 weeks of the same series
            {anomaly.unit ? ` · ${anomaly.unit}` : ""}
            {anomaly.source_name ? ` · ${anomaly.source_name}` : ""}
          </p>
          <SurveillanceLineChart
            data={anomaly.history}
            seriesLabel={anomaly.indicator ?? "Observed value"}
            height={180}
          />
        </div>
      ) : null}

      {anomaly.interpretation ? (
        <p className="mt-3 text-sm text-muted-foreground">{anomaly.interpretation}</p>
      ) : null}
      {anomaly.limitations ? (
        <p className="mt-1.5 text-xs text-muted-foreground">Limitations: {anomaly.limitations}</p>
      ) : null}
    </div>
  );
}
