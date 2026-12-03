/**
 * Documented endpoint contract for the VirusWatch surveillance backend.
 *
 * The backend (FastAPI) is the source of truth for surveillance records,
 * statistical results, AI answers, and notifications. These are the paths
 * the frontend expects; if an endpoint is not implemented yet the UI shows
 * a controlled "endpoint unavailable" state — it never substitutes mock data.
 */

import { apiDownload, apiRequest } from "./client";
import { mapAskResponse, type RawAskResponse } from "./aiMapping";
import type {
  ActivityEvent,
  AiAnswer,
  AiAskOptions,
  Anomaly,
  DataFreshness,
  DataSource,
  Disease,
  Geography,
  NotificationItem,
  Observation,
  Paginated,
  ChartAnswer,
  CompletenessResponse,
  HeatmapResponse,
  Report,
  SeriesCatalogItem,
  SeriesKey,
  SeriesPointsResponse,
  SourceRefreshAccepted,
  SummaryMetrics,
  SurveillanceObservationsResponse,
  TimeSeriesPoint,
} from "./types";

export interface ObservationQuery {
  disease?: string | undefined;
  geography?: string | undefined;
  indicator?: string | undefined;
  source?: string | undefined;
  quality?: string | undefined;
  period_from?: string | undefined;
  period_to?: string | undefined;
  q?: string | undefined;
  page?: number | undefined;
  page_size?: number | undefined;
  sort?: string | undefined;
  order?: "asc" | "desc" | undefined;
}

export const endpoints = {
  summary: "/api/summary",
  freshness: "/api/freshness",
  activity: "/api/activity",
  diseases: "/api/diseases",
  diseaseDetail: (slug: string) => `/api/diseases/${encodeURIComponent(slug)}`,
  diseaseSeries: (slug: string) => `/api/diseases/${encodeURIComponent(slug)}/series`,
  geographies: "/api/geographies",
  observations: "/api/observations",
  observationExport: "/api/observations/export",
  surveillanceObservations: "/api/v1/surveillance/observations",
  anomalies: "/api/anomalies",
  reports: "/api/reports",
  notifications: "/api/notifications",
  /** GET returns { preferences, history }; see app/api/v1/notifications.py. */
  notificationPreferences: "/api/v1/me/notifications",
  saveNotificationPreferences: "/api/v1/me/notifications/preferences",
  sources: "/api/sources",
  series: "/api/series",
  seriesPoints: "/api/series/points",
  heatmap: "/api/heatmap",
  completeness: "/api/completeness",
  aiChart: "/api/v1/ai/chart",
  sourceRefresh: (slug: string) => `/api/v1/sources/${encodeURIComponent(slug)}/refresh`,
  aiAsk: "/api/v1/ai/ask",
  /** The signed-in user, their profile and whether they hold the admin role. */
  me: "/api/v1/me",
  adminDocuments: "/api/v1/admin/documents",
  adminDocumentCatalog: "/api/v1/admin/documents/catalog",
  adminIngestDocuments: "/api/v1/admin/documents/ingest",
  adminReviewDocument: (id: string) => `/api/v1/admin/documents/${encodeURIComponent(id)}/review`,
  adminJobs: "/api/v1/admin/jobs",
  adminIngestionRuns: "/api/v1/admin/ingestion-runs",
} as const;

/** Stages the database actually records (see docs/api_admin.md). */
export type DocumentStage =
  | "not_ingested"
  | "requires_review"
  | "indexed"
  | "approved_without_chunks"
  | "rejected"
  | "superseded";

export interface AdminDocument {
  id: string;
  title: string;
  publisher: string;
  source_url: string;
  document_type: string;
  authority_level: string;
  country_code: string | null;
  disease: string | null;
  review_status: "pending" | "approved" | "rejected" | "superseded";
  chunk_count: number;
  stage: DocumentStage;
  /** Slug of a restricted data source from the same publisher host: approval is refused. */
  restricted_source: string | null;
  retrieved_at: string | null;
  updated_at: string | null;
}

export interface AdminCatalogEntry {
  slug: string;
  title: string;
  publisher: string;
  url: string;
  document_type: string;
  authority_level: string;
  disease: string | null;
  country_code: string | null;
  document_id: string | null;
  stage: DocumentStage;
}

export interface AdminJob {
  id: string;
  job_name: string;
  status: "running" | "succeeded" | "failed" | "skipped";
  started_at: string;
  completed_at: string | null;
  details: {
    filter?: string;
    sources?: string[];
    results?: { slug: string; status: string; chunks_written: number; error: string | null }[];
  } | null;
  error_summary: string | null;
}

export interface AdminIngestionRun {
  run_id: string;
  source_slug: string;
  source_name: string;
  started_at: string;
  completed_at: string | null;
  status: string;
  triggered_by: string;
  dry_run: boolean;
  records_downloaded: number;
  records_inserted: number;
  records_updated: number;
  records_rejected: number;
  error_summary: string | null;
}

/** GET /api/v1/me/notifications (app/api/v1/notifications.py). */
export interface NotificationPreferences {
  enabled: boolean;
  digest_enabled: boolean;
  alerts_enabled: boolean;
  frequency: "daily" | "weekly" | "monthly";
  timezone: string;
  local_time: string;
  weekly_day: number;
  monthly_day: number;
  minimum_alert_severity: "elevated" | "possible_anomaly";
  selected_diseases: string[];
  email_verified: boolean;
}

export interface MyNotifications {
  preferences: NotificationPreferences | null;
  recent_history: {
    id: string;
    notification_type: string;
    subject: string;
    status: string;
    attempt_count: number;
    scheduled_for: string;
    sent_at: string | null;
    delivered_at: string | null;
    error_summary: string | null;
  }[];
}

/** PUT /api/v1/me/notifications/preferences. `consent` must be true to enable delivery. */
export interface NotificationPreferencesIn {
  enabled: boolean;
  consent: boolean;
  digest_enabled: boolean;
  alerts_enabled: boolean;
  frequency: "daily" | "weekly" | "monthly";
  timezone: string;
  delivery_time: string;
  weekly_day: number;
  monthly_day: number;
  minimum_alert_severity: "elevated" | "possible_anomaly";
  selected_diseases: string[];
}

export interface MeResponse {
  id: string;
  email: string | null;
  is_admin: boolean;
  profile: { preferred_name: string | null } | null;
}

export interface ObservationExport {
  blob: Blob;
  total: number | null;
  exported: number | null;
  truncated: boolean;
  restrictedExcluded: boolean;
}

function headerCount(headers: Headers, name: string): number | null {
  const raw = headers.get(name);
  const value = raw === null ? Number.NaN : Number(raw);
  return Number.isFinite(value) ? value : null;
}

/** Appends defined, non-empty params; null/undefined are omitted (never sent as "null"). */
export function withQuery(path: string, params: Record<string, string | number | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const q = qs.toString();
  return q ? `${path}?${q}` : path;
}

/** A series key as query params. A null pathogen/stream/unit is omitted, which the backend
 *  reads as "IS NULL" — part of the series identity, not a wildcard. */
export function seriesKeyParams(key: SeriesKey): Record<string, string | undefined> {
  return {
    source: key.source,
    geography_id: key.geography_id,
    disease: key.disease,
    indicator: key.indicator,
    pathogen: key.pathogen ?? undefined,
    stream: key.stream ?? undefined,
    unit: key.unit ?? undefined,
  };
}

function displayIdentifier(value: string): string {
  return value
    .split("_")
    .map((part) => {
      if (["a", "b", "covid", "rsv", "sars", "h1n1", "h3n2"].includes(part)) {
        return part.toUpperCase();
      }
      return part.charAt(0).toUpperCase() + part.slice(1);
    })
    .join(" ");
}

function displayGeographicLevel(level: string): string {
  const labels: Record<string, string> = {
    country: "national",
    admin1: "province",
    admin2: "district",
    admin3: "subdistrict",
  };
  return labels[level] ?? level;
}

export const api = {
  getSummary: (signal?: AbortSignal) => apiRequest<SummaryMetrics>(endpoints.summary, { signal }),
  getFreshness: (signal?: AbortSignal) => apiRequest<DataFreshness>(endpoints.freshness, { signal }),
  getActivity: (signal?: AbortSignal) => apiRequest<ActivityEvent[]>(endpoints.activity, { signal }),

  getDiseases: (signal?: AbortSignal) => apiRequest<Disease[]>(endpoints.diseases, { signal }),
  getDisease: (slug: string, signal?: AbortSignal) =>
    apiRequest<Disease>(endpoints.diseaseDetail(slug), { signal }),
  getDiseaseSeries: (
    slug: string,
    signal?: AbortSignal,
    filters: { country?: string | undefined; indicator?: string | undefined } = {},
  ) => apiRequest<TimeSeriesPoint[]>(withQuery(endpoints.diseaseSeries(slug), filters), { signal }),

  getGeographies: (signal?: AbortSignal) => apiRequest<Geography[]>(endpoints.geographies, { signal }),

  getObservations: (query: ObservationQuery, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    const identifier = (value?: string) =>
      value?.trim().toLowerCase().replace(/[\s-]+/g, "_") || undefined;
    const set = (key: string, value: string | number | undefined) => {
      if (value !== undefined && value !== "") params.set(key, String(value));
    };
    set("disease", identifier(query.disease));
    set("geography", query.geography?.trim());
    set("indicator", identifier(query.indicator));
    set("source", query.source?.trim());
    set("data_status", query.quality);
    set("date_from", query.period_from);
    set("date_to", query.period_to);
    set("q", query.q?.trim());
    const sortMap: Record<string, string> = {
      period_start: "period_start",
      disease_name: "disease",
      geography_name: "geography",
      indicator: "indicator",
      value: "value",
      source: "source",
      source_publication_date: "published_at",
    };
    set("sort", sortMap[query.sort ?? "period_start"] ?? "period_start");
    set("order", query.order ?? "desc");
    const pageSize = query.page_size ?? 20;
    set("limit", pageSize);
    set("offset", ((query.page ?? 1) - 1) * pageSize);
    const qs = params.toString();
    return apiRequest<SurveillanceObservationsResponse>(
      `${endpoints.surveillanceObservations}${qs ? `?${qs}` : ""}`,
      { signal },
    ).then((response): Paginated<Observation> => ({
      items: response.data.map((item) => ({
        id: item.observation_id,
        disease_id: item.series.disease,
        disease_name: displayIdentifier(item.series.disease),
        geography_id: item.series.geography_id,
        geography_name: item.series.region_name ?? item.series.country_name,
        geographic_level: displayGeographicLevel(item.series.geographic_resolution),
        indicator: displayIdentifier(item.series.indicator),
        value: item.value,
        unit: item.unit,
        denominator: item.denominator,
        period_start: item.period_start,
        period_end: item.period_end,
        source_id: item.source.slug,
        source_name: item.source.name,
        source_url: item.source_url,
        source_publication_date: item.published_at,
        retrieved_at: item.retrieved_at,
        quality_status: item.data_status,
      })),
      total: response.page.total,
      page: Math.floor(response.page.offset / response.page.limit) + 1,
      page_size: response.page.limit,
    }));
  },

  /**
   * The complete filtered dataset as CSV (server-side, not just the visible page). Uses the
   * same filters and sort as the table. Restricted sources are never exported.
   */
  exportObservations: async (query: ObservationQuery, signal?: AbortSignal): Promise<ObservationExport> => {
    const identifier = (value?: string) =>
      value?.trim().toLowerCase().replace(/[\s-]+/g, "_") || undefined;
    const { blob, headers } = await apiDownload(
      withQuery(endpoints.observationExport, {
        disease: identifier(query.disease),
        geography: query.geography?.trim(),
        indicator: identifier(query.indicator),
        source: query.source?.trim(),
        quality: query.quality,
        period_from: query.period_from,
        period_to: query.period_to,
        q: query.q?.trim(),
        sort: query.sort,
        order: query.order,
      }),
      { signal },
    );
    return {
      blob,
      total: headerCount(headers, "X-Total-Count"),
      exported: headerCount(headers, "X-Exported-Count"),
      truncated: headers.get("X-Truncated") === "true",
      restrictedExcluded: headers.get("X-Restricted-Excluded") === "true",
    };
  },

  getMe: (signal?: AbortSignal) => apiRequest<MeResponse>(endpoints.me, { signal }),

  admin: {
    documents: (signal?: AbortSignal) =>
      apiRequest<AdminDocument[]>(endpoints.adminDocuments, { signal }),
    catalog: (signal?: AbortSignal) =>
      apiRequest<AdminCatalogEntry[]>(endpoints.adminDocumentCatalog, { signal }),
    ingestDocuments: (source: string) =>
      apiRequest<{ status: string; job_id: string; sources: string[]; message: string }>(
        endpoints.adminIngestDocuments,
        { method: "POST", body: { source } },
      ),
    reviewDocument: (id: string, decision: "approved" | "rejected" | "pending") =>
      apiRequest<{ id: string; review_status: string; stage: DocumentStage }>(
        endpoints.adminReviewDocument(id),
        { method: "POST", body: { decision } },
      ),
    jobs: (signal?: AbortSignal) => apiRequest<AdminJob[]>(endpoints.adminJobs, { signal }),
    ingestionRuns: (signal?: AbortSignal) =>
      apiRequest<AdminIngestionRun[]>(withQuery(endpoints.adminIngestionRuns, { limit: 30 }), {
        signal,
      }),
  },

  getAnomalies: (signal?: AbortSignal) => apiRequest<Anomaly[]>(endpoints.anomalies, { signal }),

  getReports: (signal?: AbortSignal) => apiRequest<Report[]>(endpoints.reports, { signal }),

  getNotifications: (signal?: AbortSignal) =>
    apiRequest<NotificationItem[]>(endpoints.notifications, { signal }),
  getNotificationPreferences: (signal?: AbortSignal) =>
    apiRequest<MyNotifications>(endpoints.notificationPreferences, { signal }),
  saveNotificationPreferences: (preferences: NotificationPreferencesIn, signal?: AbortSignal) =>
    apiRequest<{ next_delivery_utc: string; timezone: string; local_time: string }>(
      endpoints.saveNotificationPreferences,
      {
        method: "PUT",
        body: preferences,
        signal,
      },
    ),

  getSources: (signal?: AbortSignal) => apiRequest<DataSource[]>(endpoints.sources, { signal }),

  /** Stored series the caller may see (restricted sources: administrators only). */
  listSeries: (
    filters: { disease?: string | undefined; source?: string | undefined; country?: string | undefined; indicator?: string | undefined; geography_id?: string | undefined },
    signal?: AbortSignal,
  ) => apiRequest<SeriesCatalogItem[]>(withQuery(endpoints.series, filters), { signal }),

  getSeriesPoints: (
    key: SeriesKey,
    range: { date_from?: string | undefined; date_to?: string | undefined } = {},
    signal?: AbortSignal,
  ) =>
    apiRequest<SeriesPointsResponse>(
      withQuery(endpoints.seriesPoints, { ...seriesKeyParams(key), ...range }),
      { signal },
    ),

  getHeatmap: (
    group: { source: string; geography_id: string; indicator: string; stream: string | null; unit: string | null },
    range: { date_from?: string | undefined; date_to?: string | undefined } = {},
    signal?: AbortSignal,
  ) =>
    apiRequest<HeatmapResponse>(
      withQuery(endpoints.heatmap, {
        source: group.source,
        geography_id: group.geography_id,
        indicator: group.indicator,
        stream: group.stream ?? undefined,
        unit: group.unit ?? undefined,
        ...range,
      }),
      { signal },
    ),

  getCompleteness: (source: string, geographyId: string, signal?: AbortSignal) =>
    apiRequest<CompletenessResponse>(
      withQuery(endpoints.completeness, { source, geography_id: geographyId }),
      { signal },
    ),

  /** AI Chart Intelligence: real stored series only; restricted sources are never used. */
  askChart: (question: string, signal?: AbortSignal) =>
    apiRequest<ChartAnswer>(endpoints.aiChart, { method: "POST", body: { question }, signal }),
  /** Admin only: start fetching the latest data for one source (returns immediately). */
  refreshSource: (slug: string, signal?: AbortSignal) =>
    apiRequest<SourceRefreshAccepted>(endpoints.sourceRefresh(slug), { method: "POST", signal }),

  askAi: async (
    question: string,
    signal?: AbortSignal,
    options: AiAskOptions = {},
  ): Promise<AiAnswer> => {
    const body: Record<string, unknown> = { question };
    if (options.history?.length) body["history"] = options.history;
    if (options.country_code) body["country_code"] = options.country_code;
    if (options.disease) body["disease"] = options.disease;
    const response = await apiRequest<RawAskResponse>(endpoints.aiAsk, {
      method: "POST",
      body,
      signal,
    });
    return mapAskResponse(response);
  },
};
