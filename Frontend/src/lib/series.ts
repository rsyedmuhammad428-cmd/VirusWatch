import { seriesKeyParams } from "@/lib/api/endpoints";
import type { SeriesCatalogItem } from "@/lib/api/types";

export function seriesId(item: SeriesCatalogItem): string {
  return Object.values(seriesKeyParams(item.key))
    .map((v) => v ?? "")
    .join("|");
}

export function seriesOptionLabel(item: SeriesCatalogItem): string {
  return `${item.title} — ${item.source.name}${item.source.access === "restricted" ? " (restricted)" : ""}`;
}

export interface Group {
  id: string;
  label: string;
  source: string;
  sourceName: string;
  access: string;
  geography_id: string;
  geography: string;
  indicator: string;
  stream: string | null;
  unit: string | null;
  rows: number;
}

/** Like-for-like groups: one source x geography x indicator x stream x unit, >= 2 rows. */
export function heatmapGroups(catalog: SeriesCatalogItem[]): Group[] {
  const byId = new Map<string, Group>();
  for (const s of catalog) {
    const k = s.key;
    const id = [k.source, k.geography_id, k.indicator, k.stream ?? "", k.unit ?? ""].join("|");
    const g = byId.get(id);
    if (g) g.rows += 1;
    else
      byId.set(id, {
        id,
        label: `${s.indicator_label}${k.stream && k.stream !== "undefined" ? ` (${k.stream})` : ""} · ${s.geography.name} — ${s.source.name}`,
        source: k.source,
        sourceName: s.source.name,
        access: s.source.access,
        geography_id: k.geography_id,
        geography: s.geography.name,
        indicator: k.indicator,
        stream: k.stream,
        unit: k.unit,
        rows: 1,
      });
  }
  return [...byId.values()].filter((g) => g.rows >= 2).sort((a, b) => b.rows - a.rows);
}
