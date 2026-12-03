import type { SeriesCatalogItem } from "@/lib/api/types";

export interface FilterOption {
  value: string;
  label: string;
}

export interface ObservationFilterOptions {
  diseases: FilterOption[];
  indicators: FilterOption[];
  sources: FilterOption[];
  geographies: FilterOption[];
}

function sorted(map: Map<string, string>): FilterOption[] {
  return [...map.entries()]
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/**
 * Filter choices for the Surveillance Explorer, derived from the series the caller may actually
 * see (GET /api/series, RLS-scoped). Values are what the observations endpoint filters on:
 * canonical disease/indicator identifiers, source slugs and geography names.
 */
export function buildObservationFilterOptions(
  series: readonly SeriesCatalogItem[],
): ObservationFilterOptions {
  const diseases = new Map<string, string>();
  const indicators = new Map<string, string>();
  const sources = new Map<string, string>();
  const geographies = new Map<string, string>();
  for (const s of series) {
    diseases.set(s.disease, s.disease_label);
    indicators.set(s.indicator, s.indicator_label);
    sources.set(
      s.source.slug,
      s.source.access === "restricted" ? `${s.source.name} (restricted)` : s.source.name,
    );
    geographies.set(s.geography.name, `${s.geography.name} (${s.geography.level})`);
  }
  return {
    diseases: sorted(diseases),
    indicators: sorted(indicators),
    sources: sorted(sources),
    geographies: sorted(geographies),
  };
}

/**
 * Keeps a currently applied value selectable even when it is not among the options (e.g. a
 * filter remembered from an older free-text version), so the user can see it and clear it.
 */
export function withCurrent(options: FilterOption[], current: string): FilterOption[] {
  if (!current || options.some((o) => o.value === current)) return options;
  return [{ value: current, label: `${current} (no matching data)` }, ...options];
}
