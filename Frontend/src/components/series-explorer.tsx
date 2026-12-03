import { useState } from "react";
import { ExternalLink, Lock } from "lucide-react";

import { SurveillanceLineChart } from "@/components/charts";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api } from "@/lib/api/endpoints";
import { seriesId, seriesOptionLabel } from "@/lib/series";
import { useBackendQuery } from "@/lib/api/hooks";
import type { BackendStatus } from "@/lib/api/hooks";
import type { SeriesCatalogItem, TimeSeriesPoint } from "@/lib/api/types";
import { formatDateTime, formatNumber } from "@/lib/format";
import { freshnessTone, formatReportingDate } from "@/lib/source-status";

/**
 * Pick ONE stored series (source x geography x disease x pathogen x indicator x stream x unit)
 * and chart it. Everything shown comes from /api/series and /api/series/points.
 */
export function SeriesExplorer({
  status,
  filters,
  emptyTitle = "No stored series",
}: {
  status: BackendStatus | "checking";
  filters: {
    disease?: string | undefined;
    geography_id?: string | undefined;
    source?: string | undefined;
    country?: string | undefined;
  };
  emptyTitle?: string;
}) {
  const [selected, setSelected] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const catalog = useBackendQuery(
    ["series", filters],
    (signal) => api.listSeries(filters, signal),
    status,
  );
  const items = catalog.data ?? [];
  const active = items.find((i) => seriesId(i) === selected) ?? items[0];

  const points = useBackendQuery(
    ["series-points", active ? seriesId(active) : "", dateFrom, dateTo],
    (signal) =>
      api.getSeriesPoints(
        active!.key,
        { date_from: dateFrom || undefined, date_to: dateTo || undefined },
        signal,
      ),
    active ? status : "unconfigured",
  );

  if (status !== "ready") return null;
  if (catalog.isPending) return <TableSkeleton rows={4} />;
  if (catalog.isError)
    return <ErrorState description={catalog.error.message} onRetry={() => catalog.refetch()} />;
  if (!items.length || !active)
    return (
      <EmptyState
        title={emptyTitle}
        description="Nothing visible to you is stored for this selection. Restricted sources are shown to administrators only."
      />
    );

  const chartData: TimeSeriesPoint[] = (points.data?.points ?? []).map((p) => ({
    period: p.period,
    period_start: p.period_start,
    period_end: p.period_end,
    value: p.value,
    unit: active.unit,
  }));
  const tone = freshnessTone(active.freshness);
  const c = active.coverage;

  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_auto_auto]">
        <div className="space-y-1.5">
          <Label htmlFor="series-select" className="text-xs text-muted-foreground">
            Series ({items.length} available)
          </Label>
          <Select value={seriesId(active)} onValueChange={setSelected}>
            <SelectTrigger id="series-select" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent className="max-h-80">
              {items.map((item) => (
                <SelectItem key={seriesId(item)} value={seriesId(item)}>
                  {seriesOptionLabel(item)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="series-from" className="text-xs text-muted-foreground">
            From
          </Label>
          <Input
            id="series-from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="series-to" className="text-xs text-muted-foreground">
            To
          </Label>
          <Input
            id="series-to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge variant="secondary">{active.indicator_label}</Badge>
        <Badge variant="outline">unit: {active.unit ?? "—"}</Badge>
        <Badge variant="outline">
          {active.geography.name} · {active.geography.level}
        </Badge>
        {active.surveillance_stream && active.surveillance_stream !== "undefined" ? (
          <Badge variant="outline">{active.surveillance_stream}</Badge>
        ) : null}
        <Badge variant="outline">{active.source.name}</Badge>
        {active.source.access === "restricted" ? (
          <Badge
            variant="outline"
            className="border-warning/40 bg-warning/10 text-warning-foreground"
          >
            <Lock className="size-3" /> Restricted: admins only
          </Badge>
        ) : null}
        <Badge variant="outline" title={tone.description}>
          {tone.label}
        </Badge>
      </div>

      {points.isPending ? (
        <div className="h-[260px] animate-pulse rounded-lg bg-muted" />
      ) : points.isError ? (
        <ErrorState description={points.error.message} onRetry={() => points.refetch()} />
      ) : chartData.length === 0 ? (
        <EmptyState title="No observations in this date range" />
      ) : (
        <SurveillanceLineChart data={chartData} seriesLabel={active.title} />
      )}

      <dl className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-muted-foreground">Reporting periods stored</dt>
          <dd className="tnum">
            {formatReportingDate(c.first_period_start)} – {formatReportingDate(c.last_period_end)}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">With a value / missing</dt>
          <dd className="tnum">
            {formatNumber(c.periods_with_value)} / {formatNumber(c.periods_missing)}
            {c.periods_absent ? ` · ${formatNumber(c.periods_absent)} weeks not stored` : ""}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Latest value</dt>
          <dd className="tnum">
            {points.data?.summary.latest
              ? `${formatNumber(points.data.summary.latest.value)} (${points.data.summary.latest.period})`
              : "—"}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Last retrieved</dt>
          <dd className="tnum">{formatDateTime(active.last_retrieved_at)}</dd>
        </div>
      </dl>

      {points.data?.limitations.length ? (
        <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
          {points.data.limitations.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      ) : null}

      {active.source.url ? (
        <a
          href={active.source.url}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1 text-xs text-primary underline-offset-4 hover:underline"
        >
          Source: {active.source.publisher ?? active.source.name}
          <ExternalLink className="size-3" />
        </a>
      ) : null}
    </div>
  );
}
