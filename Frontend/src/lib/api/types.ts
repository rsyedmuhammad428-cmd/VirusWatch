/**
 * Domain types for the VirusWatch surveillance backend (FastAPI).
 *
 * These mirror the expected response schemas of the backend API. They are
 * intentionally tolerant (`null`-friendly) because surveillance data is
 * frequently missing or delayed; the UI must never render a missing value
 * as zero.
 */

export type GeographicLevel = "city" | "province" | "national" | "other";

export type QualityStatus = "ok" | "stale" | "incomplete" | "unverified" | string;

export interface Disease {
  id: string;
  slug: string;
  name: string;
  category?: string | null;
  description?: string | null;
}

export interface Geography {
  id: string;
  name: string;
  /** What the data actually represents — never implied. */
  level: GeographicLevel | string;
  country?: string | null;
  parent_name?: string | null;
}

export interface Observation {
  id: string;
  disease_id?: string | null;
  disease_name?: string | null;
  geography_id?: string | null;
  geography_name?: string | null;
  geographic_level?: GeographicLevel | string | null;
  indicator?: string | null;
  value: number | null;
  unit?: string | null;
  denominator?: number | string | null;
  period_start?: string | null;
  period_end?: string | null;
  source_id?: string | null;
  source_name?: string | null;
  source_url?: string | null;
  source_publication_date?: string | null;
  retrieved_at?: string | null;
  quality_status?: QualityStatus | null;
}

/** Database-backed response shape from GET /api/v1/surveillance/observations. */
export interface SurveillanceObservationResponse {
  observation_id: string;
  period_start: string;
  period_end: string;
  value: number | null;
  unit: string | null;
  numerator: number | null;
  denominator: number | null;
  data_status: string;
  quality_flags: string[];
  published_at: string | null;
  retrieved_at: string;
  source_url: string;
  source: {
    slug: string;
    name: string;
    publisher: string;
    license_name: string | null;
    terms_verified: boolean;
  };
  series: {
    geography_id: string;
    country_code: string;
    country_name: string;
    region_name: string | null;
    geographic_resolution: string;
    resolution_note: string;
    disease: string;
    pathogen: string | null;
    indicator: string;
    indicator_type: string | null;
    surveillance_stream: string | null;
    unit: string | null;
  };
}

export interface SurveillanceObservationsResponse {
  data: SurveillanceObservationResponse[];
  page: { total: number; limit: number; offset: number };
  meta: { generated_at: string; notices: string[] };
}

export interface TimeSeriesPoint {
  /** Reporting period label, e.g. "2026-W43" or "2026-10". */
  period: string;
  period_start?: string | null | undefined;
  period_end?: string | null | undefined;
  value: number | null;
  unit?: string | null | undefined;
}

export interface Anomaly {
  id: string;
  disease_name?: string | null;
  geography_name?: string | null;
  geographic_level?: GeographicLevel | string | null;
  indicator?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  observed_value?: number | null;
  baseline_value?: number | null;
  unit?: string | null;
  direction?: "increase" | "decrease" | string | null;
  magnitude?: string | number | null;
  detection_method?: string | null;
  threshold?: string | number | null;
  /** "validated" means statistically validated, not an outbreak confirmation. */
  status?: string | null;
  interpretation?: string | null;
  limitations?: string | null;
  source_quality?: QualityStatus | null;
  source_freshness?: string | null;
  created_at?: string | null;
  history?: TimeSeriesPoint[] | null;
  source_name?: string | null;
  surveillance_stream?: string | null;
  /** Every detection method that flagged this series (one card per series). */
  detection_methods?: Array<{
    method: string;
    analysis_type: string;
    status: string;
    period_start: string | null;
    period_end: string | null;
    observed_value: number | null;
    baseline_value: number | null;
    score: number | null;
    threshold: number | null;
    explanation: string | null;
  }> | null;
}

export interface Report {
  id: string;
  title: string;
  summary?: string | null;
  organization?: string | null;
  publication_date?: string | null;
  geographic_scope?: string | null;
  reporting_period?: string | null;
  document_type?: string | null;
  source_url?: string | null;
  download_url?: string | null;
}

export interface Citation {
  title: string;
  organization?: string | null;
  publication_date?: string | null;
  reporting_period?: string | null;
  page?: number | string | null;
  url?: string | null;
  data_freshness?: string | null;
  limitations?: string | null;
  /** Provenance fields supplied by the backend (all optional; absent means "not reported"). */
  marker?: string | null;
  kind?: string | null;
  licence?: string | null;
  data_status?: string | null;
  is_stale?: boolean | null;
  excerpt?: string | null;
  api_path?: string | null;
  cited_in_answer?: boolean | null;
}

export type AiAnswerMode =
  | "verified_generation"
  | "data_only"
  | "conversational"
  | "insufficient_evidence"
  | "general_background"
  /** No verified AI text; official guidance quoted word for word, with [D#] citations. */
  | "official_guidance";

export interface AiFact {
  kind: "observed" | "statistical" | "trend";
  marker: string;
  text: string;
  caveats: string[];
}

export interface AiFollowUp {
  label: string;
  question: string;
  country_code?: string | null;
  disease?: string | null;
}

export interface AiHistoryTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AiAskOptions {
  history?: AiHistoryTurn[];
  country_code?: string | null;
  disease?: string | null;
}

export interface AiEvidence {
  citations: Citation[];
  limitations?: string[] | null;
}

export interface AiAnswer {
  answer: string;
  evidence?: AiEvidence | null;
  generated_at?: string | null;
  /** Analysis the backend itself computed and validated, if any. */
  validated_analysis?: string | null;
  answer_mode?: AiAnswerMode | null;
  /** e.g. "AI interpretation" -- shown above model-written text. Empty for non-AI replies. */
  answer_label?: string | null;
  facts?: AiFact[];
  follow_ups?: AiFollowUp[];
  data_notes?: string[];
  insufficient_evidence?: boolean;
}

export interface NotificationItem {
  id: string;
  type?: string | null;
  disease?: string | null;
  geography?: string | null;
  evidence_summary?: string | null;
  citations?: Citation[] | null;
  created_at?: string | null;
  sent_at?: string | null;
  delivery_status?: string | null;
}

export interface DataSource {
  id: string;
  name: string;
  organization?: string | null;
  url?: string | null;
  supported_geographies?: string[] | null;
  supported_indicators?: string[] | null;
  last_successful_ingestion?: string | null;
  last_attempted_ingestion?: string | null;
  /**
   * Judged on the newest reporting period held vs the publisher's cadence:
   * fresh | delayed | stale | no_data | static | unknown. Never on download time.
   */
  freshness_status?: string | null;
  ingestion_error?: string | null;
  record_count?: number | null;
  slug?: string | null;
  enabled?: boolean | null;
  /** How often the PUBLISHER releases data: daily | weekly | monthly | irregular | static. */
  reporting_frequency?: string | null;
  update_cadence?: string | null;
  /** automatic | manual_upload | not_connected | static */
  acquisition?: string | null;
  /** True when VirusWatch checks this source on a schedule. */
  auto_fetch?: boolean | null;
  fetch_interval_minutes?: number | null;
  next_scheduled_fetch?: string | null;
  /** A scheduled check is well past due: the scheduler may not be running. */
  next_fetch_overdue?: boolean | null;
  last_run_status?: string | null;
  consecutive_failures?: number | null;
  /** End date of the newest reporting period this source has released (ISO date). */
  latest_reporting_period_end?: string | null;
  latest_source_published_at?: string | null;
  terms_verified?: boolean | null;
  licence_review_status?: string | null;
  /** "restricted": observations visible to administrators only (permission pending). */
  access_level?: string | null;
}

export interface SourceRefreshAccepted {
  status: string;
  source: string;
  acquisition: string;
  message: string;
}

export interface ActivityEvent {
  id: string;
  kind?: string | null;
  title: string;
  detail?: string | null;
  occurred_at?: string | null;
}

export interface SummaryMetrics {
  diseases_monitored?: number | null;
  regions_represented?: number | null;
  latest_observation_period?: string | null;
  validated_anomalies?: number | null;
  stale_or_incomplete_sources?: number | null;
}

export interface DataFreshness {
  last_successful_retrieval?: string | null;
  last_source_publication_date?: string | null;
  current_reporting_period?: string | null;
  freshness_status?: string | null;
  missing_or_delayed_sources?: string[] | null;
  /** Connected sources that are switched off: not fetched, so not counted as delayed. */
  paused_sources?: string[] | null;
  /** The cadence of the underlying data, e.g. "weekly". Never "real-time". */
  reporting_cadence?: string | null;
  /** End date of the newest reporting period across connected sources (ISO date). */
  latest_reporting_period_end?: string | null;
  sources?: Array<{
    slug: string;
    name: string;
    reporting_frequency?: string | null;
    latest_reporting_period_end?: string | null;
    freshness: string;
  }> | null;
}

export interface Paginated<T> {
  items: T[];
  total?: number | null;
  page?: number | null;
  page_size?: number | null;
}

/* ---------- Series explorer (backend: /api/series*, /api/heatmap, /api/completeness) ---------- */

/** Identity of ONE stored series. Values of different series are never merged. */
export interface SeriesKey {
  source: string;
  geography_id: string;
  disease: string;
  pathogen: string | null;
  indicator: string;
  stream: string | null;
  unit: string | null;
}

export interface SeriesCatalogItem {
  key: SeriesKey;
  title: string;
  disease: string;
  disease_label: string;
  pathogen: string | null;
  indicator: string;
  indicator_label: string;
  indicator_type: string | null;
  surveillance_stream: string | null;
  unit: string | null;
  source: {
    slug: string;
    name: string;
    publisher: string | null;
    url: string | null;
    /** "restricted" = visible to administrators only (permission pending). */
    access: "public" | "restricted" | string;
    reporting_frequency: string | null;
  };
  geography: { id: string; country_code: string | null; name: string; level: string };
  coverage: {
    first_period_start: string | null;
    last_period_end: string | null;
    periods_stored: number;
    periods_with_value: number;
    periods_missing: number;
    periods_flagged: number;
    periods_expected: number | null;
    periods_absent: number | null;
  };
  freshness: string;
  last_retrieved_at: string | null;
}

export interface SeriesPoint {
  observation_id: string;
  period: string;
  period_start: string;
  period_end: string;
  /** null = no value (missing / not reported) — never zero. */
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  data_status: string;
  quality_flags: string[];
  not_reported_provinces: string[];
  retrieved_at: string | null;
  source_url: string | null;
}

export interface SeriesSummary {
  periods: number;
  periods_with_value: number;
  periods_without_value: number;
  first_period: string | null;
  last_period: string | null;
  latest: { period: string; value: number } | null;
  previous: { period: string; value: number } | null;
  change: number | null;
  change_pct: number | null;
  minimum: { period: string; value: number } | null;
  maximum: { period: string; value: number } | null;
  periods_with_flags: number;
}

export interface SeriesPointsResponse {
  series: SeriesCatalogItem;
  points: SeriesPoint[];
  summary: SeriesSummary;
  limitations: string[];
}

export interface HeatmapCell {
  value: number | null;
  data_status: string;
}

export interface HeatmapResponse {
  source: { slug: string; name: string; access: string };
  geography: string;
  indicator: string;
  indicator_label: string;
  surveillance_stream: string | null;
  unit: string | null;
  periods: { period: string; period_start: string; period_end: string }[];
  /** cells[i] is null when nothing is stored for periods[i]. */
  rows: { disease: string; pathogen: string | null; label: string; cells: (HeatmapCell | null)[] }[];
}

export interface CompletenessResponse {
  series: SeriesCatalogItem[];
  province_reporting: {
    period: string;
    period_start: string;
    period_end: string;
    reporting_provinces: string[];
    not_reported_provinces: string[];
    reporting_share: number | null;
  }[];
}

/* ---------- AI Chart Intelligence (backend: POST /api/v1/ai/chart) ---------- */

export interface ChartAnswerSeries {
  id: string;
  label: string;
  title: string;
  points: { period: string; period_start: string; period_end: string; value: number | null; data_status: string }[];
  summary: SeriesSummary;
}

export interface ChartAnswer {
  status: "ok" | "no_data";
  question: string;
  interpretation: {
    disease: string | null;
    disease_label: string | null;
    countries: string[];
    indicator: string | null;
    indicator_label: string | null;
    indicator_from_question: boolean;
    pathogen: string | null;
    surveillance_stream: string | null;
    source: string | null;
    period: string;
    chart_type: string;
  };
  excluded_sources: string[];
  message?: string;
  available_series?: string[];
  notes?: string[];
  chart?: {
    type: "line" | "bar";
    title: string;
    unit: string | null;
    x_label: string;
    y_label: string;
    series: ChartAnswerSeries[];
    bars: { label: string; period: string; value: number }[] | null;
  };
  explanation?: string[];
  citations?: {
    source: string;
    publisher: string | null;
    source_page: string | null;
    data_urls: string[];
    series: string;
    observations_used: number;
    reporting_periods: string | null;
    retrieved: string | null;
    evidence_type: string;
  }[];
  limitations?: string[];
  generated_by?: string;
}
