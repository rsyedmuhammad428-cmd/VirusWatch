import { useState } from "react";
import { Lock } from "lucide-react";

import { SimpleBarChart } from "@/components/charts";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api } from "@/lib/api/endpoints";
import { useBackendQuery } from "@/lib/api/hooks";
import type { BackendStatus } from "@/lib/api/hooks";
import type { HeatmapCell, SeriesCatalogItem } from "@/lib/api/types";
import { heatmapGroups } from "@/lib/series";
import { formatNumber } from "@/lib/format";

function cellStyle(cell: HeatmapCell | null, rowMax: number) {
  if (!cell) return { background: "transparent" };
  if (cell.value === null)
    return {
      background:
        "repeating-linear-gradient(45deg, var(--color-muted), var(--color-muted) 3px, transparent 3px, transparent 6px)",
    };
  const share = rowMax > 0 ? cell.value / rowMax : 0;
  return {
    background: `color-mix(in oklch, var(--color-chart-1) ${Math.round(10 + share * 85)}%, transparent)`,
  };
}

export function HeatmapPanel({
  status,
  catalog,
}: {
  status: BackendStatus | "checking";
  catalog: SeriesCatalogItem[];
}) {
  const groups = heatmapGroups(catalog);
  const [groupId, setGroupId] = useState("");
  const group = groups.find((g) => g.id === groupId) ?? groups[0];
  const heat = useBackendQuery(
    ["heatmap", group?.id ?? ""],
    (signal) => api.getHeatmap(group!, {}, signal),
    group ? status : "unconfigured",
  );

  if (!groups.length)
    return (
      <EmptyState
        title="No like-for-like series groups"
        description="A heatmap needs at least two diseases or pathogens with the same source, geography, indicator and unit."
      />
    );

  const data = heat.data;
  // Latest period where at least two rows have a value: the like-for-like comparison.
  let compareIndex = -1;
  if (data) {
    for (let i = data.periods.length - 1; i >= 0; i--) {
      if (data.rows.filter((r) => r.cells[i]?.value != null).length >= 2) {
        compareIndex = i;
        break;
      }
    }
  }
  const bars =
    data && compareIndex >= 0
      ? data.rows
          .filter((r) => r.cells[compareIndex]?.value != null)
          .map((r) => ({
            label: r.label,
            value: r.cells[compareIndex]!.value as number,
            period: data.periods[compareIndex]!.period,
          }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 15)
      : [];

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <Label className="text-xs text-muted-foreground">
          Group (same source, geography, indicator, stream and unit)
        </Label>
        <Select value={group!.id} onValueChange={setGroupId}>
          <SelectTrigger className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-h-80">
            {groups.map((g) => (
              <SelectItem key={g.id} value={g.id}>
                {g.label} ({g.rows}){g.access === "restricted" ? " — restricted" : ""}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {group!.access === "restricted" ? (
        <Badge
          variant="outline"
          className="border-warning/40 bg-warning/10 text-warning-foreground"
        >
          <Lock className="size-3" /> Restricted source: visible to administrators only
        </Badge>
      ) : null}

      {heat.isPending ? (
        <TableSkeleton rows={6} />
      ) : heat.isError ? (
        <ErrorState description={heat.error.message} onRetry={() => heat.refetch()} />
      ) : !data || !data.rows.length ? (
        <EmptyState title="No stored values for this group" />
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="border-collapse text-[11px]">
              <thead>
                <tr>
                  <th className="sticky left-0 z-10 bg-card px-2 py-1 text-left font-medium">
                    {data.indicator_label} ({data.unit})
                  </th>
                  {data.periods.map((p) => (
                    <th
                      key={p.period}
                      className="px-0.5 py-1 font-normal text-muted-foreground [writing-mode:vertical-rl]"
                    >
                      {p.period}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row) => {
                  const rowMax = Math.max(0, ...row.cells.map((c) => c?.value ?? 0));
                  return (
                    <tr key={row.label}>
                      <th
                        scope="row"
                        className="sticky left-0 z-10 whitespace-nowrap bg-card px-2 py-0.5 text-left font-normal"
                      >
                        {row.label}
                      </th>
                      {row.cells.map((cell, i) => (
                        <td
                          key={data.periods[i]!.period}
                          className="h-5 min-w-5 border border-background"
                          style={cellStyle(cell, rowMax)}
                          title={`${row.label} · ${data.periods[i]!.period}: ${
                            !cell
                              ? "not stored"
                              : cell.value === null
                                ? `no value (${cell.data_status})`
                                : formatNumber(cell.value)
                          }`}
                        />
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-muted-foreground">
            Colour is scaled within each row (rows differ by orders of magnitude), so compare shapes
            across rows, not shades. Hatched: stored with no value. Blank: nothing stored. Source:{" "}
            {data.source.name} · {data.geography}.
          </p>
          {bars.length >= 2 ? (
            <div>
              <p className="mb-1 text-sm font-medium">
                Comparison at {bars[0]!.period} ({data.indicator_label}, {data.unit})
              </p>
              <SimpleBarChart
                data={bars}
                unit={data.unit}
                height={Math.max(160, bars.length * 26)}
              />
              <p className="text-xs text-muted-foreground">
                Same source, geography, indicator and unit; one reporting period; values as stored.
              </p>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

export function CompletenessPanel({
  status,
  catalog,
}: {
  status: BackendStatus | "checking";
  catalog: SeriesCatalogItem[];
}) {
  const pairs = Array.from(
    new Map(catalog.map((s) => [`${s.key.source}|${s.key.geography_id}`, s])).values(),
  );
  const [pairId, setPairId] = useState("");
  const pair = pairs.find((p) => `${p.key.source}|${p.key.geography_id}` === pairId) ?? pairs[0];
  const comp = useBackendQuery(
    ["completeness", pair ? `${pair.key.source}|${pair.key.geography_id}` : ""],
    (signal) => api.getCompleteness(pair!.key.source, pair!.key.geography_id, signal),
    pair ? status : "unconfigured",
  );
  if (!pair) return <EmptyState title="No stored series" />;

  const provinces = comp.data?.province_reporting ?? [];
  const silentCounts = new Map<string, number>();
  for (const w of provinces)
    for (const p of w.not_reported_provinces) silentCounts.set(p, (silentCounts.get(p) ?? 0) + 1);

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <Label className="text-xs text-muted-foreground">Source and geography</Label>
        <Select value={`${pair.key.source}|${pair.key.geography_id}`} onValueChange={setPairId}>
          <SelectTrigger className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {pairs.map((p) => (
              <SelectItem
                key={`${p.key.source}|${p.key.geography_id}`}
                value={`${p.key.source}|${p.key.geography_id}`}
              >
                {p.source.name} · {p.geography.name}
                {p.source.access === "restricted" ? " — restricted" : ""}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {comp.isPending ? (
        <TableSkeleton rows={5} />
      ) : comp.isError ? (
        <ErrorState description={comp.error.message} onRetry={() => comp.refetch()} />
      ) : (
        <>
          <ul className="space-y-2">
            {comp.data!.series.slice(0, 30).map((s) => {
              const c = s.coverage;
              const total = Math.max(c.periods_expected ?? c.periods_stored, c.periods_stored, 1);
              const pct = (n: number) => `${(n / total) * 100}%`;
              const absent = Math.max(0, total - c.periods_stored);
              return (
                <li key={`${s.title}|${s.key.pathogen}|${s.key.stream}`} className="text-xs">
                  <div className="mb-0.5 flex justify-between gap-2">
                    <span className="truncate">{s.title}</span>
                    <span className="tnum shrink-0 text-muted-foreground">
                      {c.periods_with_value}/{total} weeks with a value
                    </span>
                  </div>
                  <div
                    className="flex h-2.5 overflow-hidden rounded bg-muted"
                    aria-label={`${c.periods_with_value} with value, ${c.periods_missing} missing, ${absent} not stored`}
                  >
                    <div
                      style={{
                        width: pct(c.periods_with_value),
                        background: "var(--color-chart-1)",
                      }}
                    />
                    <div
                      style={{ width: pct(c.periods_missing), background: "var(--color-warning)" }}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
          <p className="text-xs text-muted-foreground">
            Blue: weeks with a value · amber: stored as missing · grey: expected weekly periods not
            stored at all.
          </p>
          {provinces.length ? (
            <div className="space-y-2">
              <p className="text-sm font-medium">
                Province reporting per week ({provinces.length} weeks)
              </p>
              <div className="flex h-10 items-end gap-0.5">
                {provinces.map((w) => (
                  <div
                    key={w.period}
                    className="flex-1 rounded-t"
                    style={{
                      height: `${Math.round((w.reporting_share ?? 0) * 100)}%`,
                      background: "var(--color-chart-2)",
                    }}
                    title={`${w.period}: ${w.reporting_provinces.length} reporting; not reported: ${w.not_reported_provinces.join(", ") || "none"}`}
                  />
                ))}
              </div>
              <p className="text-xs text-muted-foreground">
                Not reported:{" "}
                {[...silentCounts.entries()]
                  .sort((a, b) => b[1] - a[1])
                  .map(([p, n]) => `${p} in ${n} of ${provinces.length} weeks`)
                  .join("; ") || "none"}
                . Totals for those weeks exclude these provinces and are not national figures.
              </p>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
