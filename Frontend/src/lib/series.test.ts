import { describe, expect, it } from "vitest";

import { seriesKeyParams, withQuery } from "@/lib/api/endpoints";
import type { SeriesCatalogItem } from "@/lib/api/types";
import { heatmapGroups, seriesId } from "@/lib/series";

// TEST FIXTURES (shape of /api/series items), not real observations.
function item(
  over: Partial<SeriesCatalogItem["key"]> & { access?: string } = {},
): SeriesCatalogItem {
  const key = {
    source: "who_flunet",
    geography_id: "g-pk",
    disease: "influenza",
    pathogen: null,
    indicator: "influenza_positive_count",
    stream: "sentinel",
    unit: "specimens",
    ...over,
  };
  return {
    key,
    title: "t",
    disease: key.disease,
    disease_label: "Influenza",
    pathogen: key.pathogen,
    indicator: key.indicator,
    indicator_label: "Influenza Positive Count",
    indicator_type: null,
    surveillance_stream: key.stream,
    unit: key.unit,
    source: {
      slug: key.source,
      name: "WHO FluNet",
      publisher: null,
      url: null,
      access: over.access ?? "public",
      reporting_frequency: "weekly",
    },
    geography: { id: key.geography_id, country_code: "PK", name: "Pakistan", level: "national" },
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
    freshness: "fresh",
    last_retrieved_at: null,
  } as SeriesCatalogItem;
}

describe("series query parameters", () => {
  it("omits a null pathogen/stream (the backend reads that as IS NULL), never sends 'null'", () => {
    const url = withQuery("/api/series/points", seriesKeyParams(item({ stream: null }).key));
    expect(url).not.toContain("null");
    expect(url).not.toContain("pathogen=");
    expect(url).not.toContain("stream=");
    expect(url).toContain("indicator=influenza_positive_count");
  });

  it("distinguishes series that differ only by pathogen", () => {
    expect(seriesId(item())).not.toBe(seriesId(item({ pathogen: "influenza_a" })));
  });
});

describe("heatmap groups", () => {
  it("groups only like-for-like series and needs at least two rows", () => {
    const groups = heatmapGroups([
      item(),
      item({ pathogen: "influenza_a" }),
      item({ pathogen: "influenza_b" }),
      item({ stream: "nonsentinel" }), // different stream: separate group (only one row)
      item({ indicator: "specimens_processed" }), // different indicator: separate group
      item({ source: "cdc_fluview" }), // different source: separate group
    ]);
    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({
      source: "who_flunet",
      stream: "sentinel",
      unit: "specimens",
      rows: 3,
    });
  });

  it("carries the restricted flag so the UI can label it", () => {
    const groups = heatmapGroups([
      item({ source: "pk_nih_weekly_bulletin", disease: "malaria", access: "restricted" }),
      item({ source: "pk_nih_weekly_bulletin", disease: "dengue", access: "restricted" }),
    ]);
    expect(groups[0]?.access).toBe("restricted");
  });
});
