import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { TimeSeriesPoint } from "@/lib/api/types";
import { formatNumber } from "@/lib/format";

/**
 * Surveillance time-series chart. Missing observations are rendered as gaps
 * (connectNulls=false) — never converted to zero.
 */
export function SurveillanceLineChart({
  data,
  seriesLabel,
  height = 260,
}: {
  data: TimeSeriesPoint[];
  seriesLabel: string;
  height?: number;
}) {
  const unit = data.find((d) => d.value !== null)?.unit ?? "";
  const tooltipUnit = unit ? ` ${unit}` : "";

  return (
    <div style={{ width: "100%", height }}>
      <ResponsiveContainer>
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" vertical={false} />
          <XAxis
            dataKey="period"
            tick={{ fontSize: 11, fill: "var(--color-muted-foreground)" }}
            tickLine={false}
            axisLine={{ stroke: "var(--color-border)" }}
          />
          <YAxis
            tick={{ fontSize: 11, fill: "var(--color-muted-foreground)" }}
            tickLine={false}
            axisLine={false}
            width={56}
          />
          <Tooltip
            contentStyle={{
              background: "var(--color-popover)",
              border: "1px solid var(--color-border)",
              borderRadius: 8,
              fontSize: 12,
            }}
            labelStyle={{ color: "var(--color-foreground)", fontWeight: 600 }}
            formatter={(value) => {
              const v = value as number | string | null | undefined;
              if (v === null || v === undefined || v === "") {
                return ["No observation", seriesLabel];
              }
              return [`${formatNumber(Number(v))}${tooltipUnit}`, seriesLabel];
            }}
          />
          <Line
            type="monotone"
            dataKey="value"
            name={seriesLabel}
            stroke="var(--color-chart-1)"
            strokeWidth={2}
            // Small dots keep a value visible even when both neighbours are missing.
            dot={{ r: 2 }}
            connectNulls={false}
            activeDot={{ r: 4 }}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

const PALETTE = [
  "var(--color-chart-1)",
  "var(--color-chart-2)",
  "var(--color-chart-3)",
  "var(--color-chart-4)",
  "var(--color-chart-5)",
];

/**
 * Several like-for-like series on one axis (same indicator, unit, source and stream — the
 * backend only returns such groups). Gaps stay gaps; values are never interpolated.
 */
export function MultiSeriesLineChart({
  series,
  unit,
  height = 280,
}: {
  series: { id: string; label: string; points: { period: string; value: number | null }[] }[];
  unit?: string | null;
  height?: number;
}) {
  const periods = Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.period)))).sort();
  const rows = periods.map((period) => {
    const row: Record<string, string | number | null> = { period };
    for (const s of series) {
      const point = s.points.find((p) => p.period === period);
      row[s.id] = point ? point.value : null;
    }
    return row;
  });
  const suffix = unit === "percent" ? "%" : unit ? ` ${unit}` : "";
  return (
    <div style={{ width: "100%", height }}>
      <ResponsiveContainer>
        <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 4, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" vertical={false} />
          <XAxis dataKey="period" tick={{ fontSize: 11, fill: "var(--color-muted-foreground)" }} tickLine={false} />
          <YAxis tick={{ fontSize: 11, fill: "var(--color-muted-foreground)" }} tickLine={false} axisLine={false} width={56} />
          <Tooltip
            contentStyle={{ background: "var(--color-popover)", border: "1px solid var(--color-border)", borderRadius: 8, fontSize: 12 }}
            formatter={(value, name) => {
              const v = value as number | null | undefined;
              const label = series.find((s) => s.id === name)?.label ?? String(name);
              return v === null || v === undefined ? ["No observation", label] : [`${formatNumber(Number(v))}${suffix}`, label];
            }}
          />
          {series.length > 1 ? (
            <Legend formatter={(id) => series.find((s) => s.id === id)?.label ?? id} wrapperStyle={{ fontSize: 12 }} />
          ) : null}
          {series.map((s, i) => (
            <Line
              key={s.id}
              type="monotone"
              dataKey={s.id}
              stroke={PALETTE[i % PALETTE.length]}
              strokeWidth={2}
              dot={{ r: 2 }}
              connectNulls={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Bars for like-for-like values at stated periods (never aggregated across periods). */
export function SimpleBarChart({
  data,
  unit,
  height = 280,
}: {
  data: { label: string; value: number; period?: string }[];
  unit?: string | null;
  height?: number;
}) {
  const suffix = unit === "percent" ? "%" : unit ? ` ${unit}` : "";
  return (
    <div style={{ width: "100%", height }}>
      <ResponsiveContainer>
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, bottom: 4, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" horizontal={false} />
          <XAxis type="number" tick={{ fontSize: 11, fill: "var(--color-muted-foreground)" }} tickLine={false} />
          <YAxis type="category" dataKey="label" width={150} tick={{ fontSize: 11, fill: "var(--color-muted-foreground)" }} tickLine={false} />
          <Tooltip
            contentStyle={{ background: "var(--color-popover)", border: "1px solid var(--color-border)", borderRadius: 8, fontSize: 12 }}
            formatter={(value, _name, item) => [
              `${formatNumber(Number(value))}${suffix}`,
              (item?.payload as { period?: string } | undefined)?.period ?? "",
            ]}
          />
          <Bar dataKey="value" fill="var(--color-chart-1)" radius={[0, 4, 4, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
