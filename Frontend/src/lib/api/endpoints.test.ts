import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./client", () => ({ apiRequest: vi.fn() }));

import { api, endpoints } from "./endpoints";
import { apiRequest } from "./client";
import type { SurveillanceObservationsResponse } from "./types";

const response: SurveillanceObservationsResponse = {
  data: [
    {
      observation_id: "observation-1",
      period_start: "2026-10-01",
      period_end: "2026-10-07",
      value: null,
      unit: null,
      numerator: null,
      denominator: null,
      data_status: "missing",
      quality_flags: [],
      published_at: null,
      retrieved_at: "2026-10-08T12:00:00Z",
      source_url: "https://example.test/source",
      source: {
        slug: "who_flunet",
        name: "WHO FluNet",
        publisher: "World Health Organization",
        license_name: null,
        terms_verified: false,
      },
      series: {
        geography_id: "geography-1",
        country_code: "PK",
        country_name: "Pakistan",
        region_name: "Sindh",
        geographic_resolution: "admin1",
        resolution_note: "Data describe only the admin1-level area 'Sindh'.",
        disease: "influenza_a",
        pathogen: null,
        indicator: "influenza_positivity",
        indicator_type: "laboratory_positivity",
        surveillance_stream: "sentinel",
        unit: "percent",
      },
    },
  ],
  page: { total: 31, limit: 20, offset: 20 },
  meta: { generated_at: "2026-10-08T12:00:00Z", notices: ["Missing is not zero."] },
};

describe("database-backed observation API adapter", () => {
  beforeEach(() => vi.clearAllMocks());

  it("maps UI filters to the versioned endpoint and flattens provenance without filling nulls", async () => {
    vi.mocked(apiRequest).mockResolvedValueOnce(response as never);

    const result = await api.getObservations({
      disease: "Influenza A",
      geography: "Sindh",
      indicator: "Influenza Positivity",
      source: "WHO",
      quality: "missing",
      period_from: "2026-10-01",
      period_to: "2026-10-31",
      q: "lab",
      page: 2,
      page_size: 20,
      sort: "value",
      order: "asc",
    });

    expect(apiRequest).toHaveBeenCalledTimes(1);
    const [path] = vi.mocked(apiRequest).mock.calls[0] ?? [];
    expect(path).toContain(endpoints.surveillanceObservations);
    const params = new URLSearchParams(String(path).split("?")[1]);
    expect(Object.fromEntries(params)).toEqual({
      disease: "influenza_a",
      geography: "Sindh",
      indicator: "influenza_positivity",
      source: "WHO",
      data_status: "missing",
      date_from: "2026-10-01",
      date_to: "2026-10-31",
      q: "lab",
      sort: "value",
      order: "asc",
      limit: "20",
      offset: "20",
    });

    expect(result.total).toBe(31);
    expect(result.page).toBe(2);
    expect(result.items[0]).toMatchObject({
      id: "observation-1",
      disease_name: "Influenza A",
      geography_name: "Sindh",
      geographic_level: "province",
      indicator: "Influenza Positivity",
      value: null,
      denominator: null,
      quality_status: "missing",
      source_name: "WHO FluNet",
      source_url: "https://example.test/source",
    });
  });
});
