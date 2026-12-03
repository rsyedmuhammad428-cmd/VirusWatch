import { describe, expect, it } from "vitest";

import type { SeriesCatalogItem } from "@/lib/api/types";
import { buildObservationFilterOptions, withCurrent } from "./observation-filters";

function series(overrides: Partial<SeriesCatalogItem> = {}): SeriesCatalogItem {
  return {
    key: {
      source: "who_flunet",
      geography_id: "g1",
      disease: "influenza",
      pathogen: null,
      indicator: "influenza_positivity",
      stream: "sentinel",
      unit: "percent",
    },
    title: "t",
    disease: "influenza",
    disease_label: "Influenza",
    pathogen: null,
    indicator: "influenza_positivity",
    indicator_label: "Influenza positivity",
    indicator_type: "laboratory_positivity",
    surveillance_stream: "sentinel",
    unit: "percent",
    source: {
      slug: "who_flunet",
      name: "WHO FluNet",
      publisher: "WHO",
      url: null,
      access: "public",
      reporting_frequency: "weekly",
    },
    geography: { id: "g1", country_code: "PK", name: "Pakistan", level: "national" },
    coverage: {
      first_period_start: null,
      last_period_end: null,
      periods_stored: 1,
      periods_with_value: 1,
      periods_missing: 0,
      periods_flagged: 0,
      periods_expected: null,
      periods_absent: null,
    },
    freshness: "current",
    last_retrieved_at: null,
    ...overrides,
  } as SeriesCatalogItem;
}

describe("buildObservationFilterOptions", () => {
  it("deduplicates and sorts options using canonical identifiers as values", () => {
    const options = buildObservationFilterOptions([
      series(),
      series({ indicator: "specimens_tested", indicator_label: "Specimens tested" }),
      series({
        disease: "dengue",
        disease_label: "Dengue",
        source: { ...series().source, slug: "pk_nih_weekly_bulletin", name: "NIH", access: "restricted" },
        geography: { id: "g2", country_code: "PK", name: "Sindh", level: "province" },
      }),
    ]);
    expect(options.diseases).toEqual([
      { value: "dengue", label: "Dengue" },
      { value: "influenza", label: "Influenza" },
    ]);
    expect(options.indicators.map((o) => o.value)).toEqual([
      "influenza_positivity",
      "specimens_tested",
    ]);
    expect(options.sources).toContainEqual({ value: "pk_nih_weekly_bulletin", label: "NIH (restricted)" });
    expect(options.geographies).toContainEqual({ value: "Sindh", label: "Sindh (province)" });
  });

  it("returns empty lists when no series are visible", () => {
    expect(buildObservationFilterOptions([]).diseases).toEqual([]);
  });
});

describe("withCurrent", () => {
  it("keeps a stale applied value visible so it can be cleared", () => {
    const opts = [{ value: "influenza", label: "Influenza" }];
    expect(withCurrent(opts, "influenza")).toBe(opts);
    expect(withCurrent(opts, "")).toBe(opts);
    expect(withCurrent(opts, "pakistan")[0]).toEqual({ value: "pakistan", label: "pakistan (no matching data)" });
  });
});
