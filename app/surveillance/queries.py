"""SQL for the surveillance and sources endpoints (bound parameters only).

Every filter is optional and written as `cast(:x as text) is null or ...` so one statement serves
all combinations. Tests run these verbatim on PostgreSQL (tests/db/test_surveillance_sql.py) and
check them against the routers' parameters (tests/test_sql_contract.py).

Public statements run as role `anon`, so row-level security decides what is visible.
"""

from __future__ import annotations

# Series filter shared by several statements. Columns: g = geographies, o = observations.
_SERIES_FILTER = """
   and (cast(:country as text) is null or g.country_code = :country)
   and (cast(:disease as text) is null or o.disease = :disease)
   and (cast(:indicator as text) is null or o.indicator = :indicator)
   and (cast(:stream as text) is null or o.surveillance_stream = :stream)
"""

_OBSERVATION_COLUMNS = """
       o.id::text                           as observation_id,
       g.country_code                       as country_code,
       g.country_name                       as country_name,
       g.region_name                       as region_name,
       g.admin_level                        as geographic_resolution,
       o.geography_id::text                 as geography_id,
       o.disease                            as disease,
       o.pathogen                           as pathogen,
       o.indicator                          as indicator,
       o.indicator_type                     as indicator_type,
       o.surveillance_stream                as surveillance_stream,
       o.reporting_period_start             as period_start,
       o.reporting_period_end               as period_end,
       o.value_numeric                      as value,
       o.unit                               as unit,
       o.numerator                          as numerator,
       o.denominator                        as denominator,
       o.data_status                        as data_status,
       array_to_json(o.quality_flags)::text as quality_flags,
       o.published_at                       as published_at,
       o.retrieved_at                       as retrieved_at,
       o.source_url                         as source_url,
       s.slug                               as source_slug,
       s.name                               as source_name,
       s.publisher                          as source_publisher,
       s.license_name                       as license_name,
       (s.terms_verified_at is not null)    as terms_verified,
       s.access_level                       as source_access
"""

_OBSERVATION_FROM = """
  from public.observations o
  join public.geographies g on g.id = o.geography_id
  join public.data_sources s on s.id = o.data_source_id
"""

GEOGRAPHIES = """
select g.id::text            as geography_id,
       g.country_code        as country_code,
       g.country_name        as country_name,
       g.admin_level         as geographic_resolution,
       g.region_name         as region_name,
       g.code_system         as code_system,
       count(o.id)           as observation_count,
       min(o.reporting_period_start) as first_period_start,
       max(o.reporting_period_end)   as latest_period_end
  from public.geographies g
  join public.observations o on o.geography_id = g.id
 group by g.id
 order by g.country_code, g.admin_level, g.region_name nulls first
"""

OBSERVATIONS = (
    "select"
    + _OBSERVATION_COLUMNS
    + ",\n       count(*) over () as total_count\n"
    + _OBSERVATION_FROM
    + " where true"
    + _SERIES_FILTER
    + """   and (cast(:geography as text) is null or
          coalesce(g.region_name, g.country_name) ilike '%' || :geography || '%')
   and (cast(:source as text) is null or
          (s.slug ilike '%' || :source || '%' or s.name ilike '%' || :source || '%'))
   and (cast(:data_status as text) is null or o.data_status = :data_status)
   and (cast(:q as text) is null or
          concat_ws(' ', o.disease, o.pathogen, o.indicator, g.region_name, g.country_name,
                    s.name, s.publisher) ilike '%' || :q || '%')
   and (cast(:date_from as date) is null or o.reporting_period_end >= :date_from)
   and (cast(:date_to as date) is null or o.reporting_period_start <= :date_to)
 order by
   case when :sort = 'period_start' and :order = 'asc' then o.reporting_period_start end asc,
   case when :sort = 'period_start' and :order = 'desc' then o.reporting_period_start end desc,
   case when :sort = 'disease' and :order = 'asc' then o.disease end asc,
   case when :sort = 'disease' and :order = 'desc' then o.disease end desc,
   case when :sort = 'geography' and :order = 'asc' then coalesce(g.region_name, g.country_name) end asc,
   case when :sort = 'geography' and :order = 'desc' then coalesce(g.region_name, g.country_name) end desc,
   case when :sort = 'indicator' and :order = 'asc' then o.indicator end asc,
   case when :sort = 'indicator' and :order = 'desc' then o.indicator end desc,
   case when :sort = 'value' and :order = 'asc' then o.value_numeric end asc,
   case when :sort = 'value' and :order = 'desc' then o.value_numeric end desc nulls last,
   case when :sort = 'published_at' and :order = 'asc' then o.published_at end asc,
   case when :sort = 'published_at' and :order = 'desc' then o.published_at end desc nulls last,
   case when :sort = 'source' and :order = 'asc' then s.name end asc,
   case when :sort = 'source' and :order = 'desc' then s.name end desc,
   o.reporting_period_end desc, o.id
 limit :limit offset :offset
"""
)

LATEST_OBSERVATIONS = (
    "select distinct on (o.geography_id, o.disease, o.pathogen, o.indicator, o.surveillance_stream)"
    + _OBSERVATION_COLUMNS
    + _OBSERVATION_FROM
    + " where true"
    + _SERIES_FILTER
    + """ order by o.geography_id, o.disease, o.pathogen, o.indicator, o.surveillance_stream,
          o.reporting_period_end desc
"""
)

# Chronological observations of series, for charts and comparisons.
SERIES_POINTS = (
    "select"
    + _OBSERVATION_COLUMNS
    + _OBSERVATION_FROM
    + " where true"
    + _SERIES_FILTER
    + """   and (cast(:date_from as date) is null or o.reporting_period_end >= :date_from)
   and (cast(:date_to as date) is null or o.reporting_period_start <= :date_to)
 order by g.country_code, o.surveillance_stream nulls first, o.reporting_period_start
 limit :limit
"""
)

# Same indicator and stream across several countries, chronological, for side-by-side display.
COMPARISON_POINTS = (
    "select"
    + _OBSERVATION_COLUMNS
    + _OBSERVATION_FROM
    + """ where o.indicator = :indicator
   and o.surveillance_stream is not distinct from cast(:stream as text)
   and g.country_code in (select jsonb_array_elements_text(cast(:countries as jsonb)))
   and (cast(:date_from as date) is null or o.reporting_period_end >= :date_from)
   and (cast(:date_to as date) is null or o.reporting_period_start <= :date_to)
 order by g.country_code, o.reporting_period_start
 limit :limit
"""
)

_ANALYSIS_COLUMNS = """
       a.id::text                   as analysis_id,
       g.country_code               as country_code,
       g.country_name               as country_name,
       g.region_name               as region_name,
       g.admin_level                as geographic_resolution,
       a.geography_id::text         as geography_id,
       a.disease                    as disease,
       a.pathogen                   as pathogen,
       a.indicator                  as indicator,
       a.surveillance_stream        as surveillance_stream,
       a.analysis_type              as analysis_type,
       a.status                     as status,
       a.analysis_period_start      as period_start,
       a.analysis_period_end        as period_end,
       a.baseline_period_start      as baseline_start,
       a.baseline_period_end        as baseline_end,
       a.latest_observation_end     as latest_observation_end,
       a.observed_value             as observed_value,
       a.baseline_value             as baseline_value,
       a.effect_size                as effect_size,
       a.score                      as score,
       a.threshold                  as threshold,
       a.confidence_or_uncertainty::text as uncertainty,
       a.methodology_version        as methodology_version,
       a.missing_data_handling      as missing_data_handling,
       a.limitations                as limitations,
       cardinality(a.input_observation_ids) as input_count,
       a.explanation                as explanation,
       a.created_at                 as computed_at
"""

# Newest result per series and analysis type (RLS hides results under review or rejected).
LATEST_ANALYSES = (
    "select distinct on (a.geography_id, a.disease, a.pathogen, a.indicator,\n"  # noqa: S608 (constant fragments only)
    "                    a.surveillance_stream, a.analysis_type)"
    + _ANALYSIS_COLUMNS
    + """  from public.analysis_results a
  join public.geographies g on g.id = a.geography_id
 where (cast(:country as text) is null or g.country_code = :country)
   and (cast(:disease as text) is null or a.disease = :disease)
   and (cast(:indicator as text) is null or a.indicator = :indicator)
   and (cast(:stream as text) is null or a.surveillance_stream = :stream)
 order by a.geography_id, a.disease, a.pathogen, a.indicator, a.surveillance_stream,
          a.analysis_type, a.analysis_period_end desc, a.created_at desc
"""
)

SOURCES = """
select s.id::text          as source_id,
       s.slug              as slug,
       s.name              as name,
       s.publisher         as publisher,
       s.source_url        as source_url,
       s.source_type       as source_type,
       s.update_cadence    as update_cadence,
       s.enabled           as enabled,
       s.license_name      as license_name,
       s.license_url       as license_url,
       (s.terms_verified_at is not null) as terms_verified
  from public.data_sources s
 order by s.slug
"""

# Backend-only (service role): the freshness view exposes operational run status.
SOURCE_STATUS = """
select f.data_source_id::text          as source_id,
       f.slug                          as slug,
       f.name                          as name,
       f.enabled                       as enabled,
       f.update_cadence                as update_cadence,
       f.last_successful_run_at        as last_successful_run_at,
       f.last_run_status               as last_run_status,
       f.latest_reporting_period_end   as latest_reporting_period_end,
       f.latest_published_at           as latest_published_at,
       f.latest_retrieved_at           as latest_retrieved_at,
       f.publisher                     as publisher,
       f.source_url                    as source_url,
       f.terms_verified                as terms_verified,
       f.reporting_frequency           as reporting_frequency,
       f.fetch_interval_minutes        as fetch_interval_minutes,
       f.next_fetch_at                 as next_fetch_at,
       f.consecutive_failures          as consecutive_failures,
       f.last_attempt_at               as last_attempt_at,
       f.latest_source_published_at    as latest_source_published_at,
       f.observation_count             as observation_count,
       f.licence_review_status         as licence_review_status,
       f.license_name                  as license_name,
       f.license_url                   as license_url,
       (select ds.access_level from public.data_sources ds where ds.id = f.data_source_id)
                                       as access_level,
       now()                           as db_now
  from public.source_freshness f
 order by f.slug
"""

# Admin only: includes error text.
SOURCE_RUNS = """
select r.id::text            as run_id,
       r.started_at          as started_at,
       r.completed_at        as completed_at,
       r.status              as status,
       r.triggered_by        as triggered_by,
       r.dry_run             as dry_run,
       r.records_downloaded  as records_downloaded,
       r.records_inserted    as records_inserted,
       r.records_updated     as records_updated,
       r.records_rejected    as records_rejected,
       r.checksum            as checksum,
       r.source_published_at as source_published_at,
       r.error_summary       as error_summary
  from public.ingestion_runs r
 where r.data_source_id = cast(:source_id as uuid)
 order by r.started_at desc
 limit :limit
"""

# --- Frontend status pages (/api/sources, /api/summary, /api/activity) ---------------------

# What each source actually covers, derived from stored observations (never a hand-written list).
SOURCE_COVERAGE = """
select o.data_source_id::text                                    as source_id,
       array_agg(distinct g.country_name order by g.country_name) as geographies,
       array_agg(distinct o.disease order by o.disease)           as diseases
  from public.observations o
  join public.geographies g on g.id = o.geography_id
 group by o.data_source_id
"""

SUMMARY_COUNTS = """
select (select count(distinct o.disease) from public.observations o)        as diseases,
       (select count(distinct o.geography_id) from public.observations o)   as regions,
       (select max(o.reporting_period_end) from public.observations o)      as latest_period_end,
       (select count(*) from public.analysis_results a
         where a.review_status = 'approved'
           and a.status in ('elevated', 'possible_anomaly', 'confirmed_by_source'))
                                                                             as validated_anomalies
"""

# Finished, non-dry-run ingestion runs. No error text: that stays on the admin runs endpoint.
RECENT_RUNS = """
select r.id::text            as run_id,
       s.slug                as slug,
       s.name                as name,
       r.status              as status,
       r.triggered_by        as triggered_by,
       coalesce(r.completed_at, r.started_at) as occurred_at,
       r.records_inserted    as records_inserted,
       r.records_updated     as records_updated,
       r.metadata_json ->> 'latest_period_end' as latest_period_end
  from public.ingestion_runs r
  join public.data_sources s on s.id = r.data_source_id
 where not r.dry_run
   and r.status <> 'running'
 order by coalesce(r.completed_at, r.started_at) desc
 limit :limit
"""

# --- Frontend compatibility routes (/api/diseases, /api/reports, /api/notifications) -------

# Diseases that actually have stored observations, with what backs them. Runs as `anon`.
DISEASES = """
select o.disease                                         as disease,
       count(*)                                          as observation_count,
       count(distinct o.geography_id)                    as geography_count,
       array_agg(distinct s.name order by s.name)        as source_names,
       array_agg(distinct o.indicator order by o.indicator) as indicators,
       array_agg(distinct g.country_name order by g.country_name) as countries,
       min(o.reporting_period_start)                     as first_period_start,
       max(o.reporting_period_end)                       as latest_period_end
  from public.observations o
  join public.data_sources s on s.id = o.data_source_id
  join public.geographies g on g.id = o.geography_id
 where (cast(:disease as text) is null or o.disease = :disease)
 group by o.disease
 order by count(*) desc, o.disease
"""

# Approved documents only (RLS enforces the same rule for `anon`).
DOCUMENTS = """
select d.id::text                                as id,
       d.title                                   as title,
       d.publisher                               as publisher,
       d.source_url                              as source_url,
       d.document_type                           as document_type,
       d.authority_level                         as authority_level,
       d.country_code                            as country_code,
       d.disease                                 as disease,
       d.published_at                            as published_at,
       d.metadata_json ->> 'summary'             as summary,
       d.metadata_json ->> 'reporting_period'    as reporting_period
  from public.documents d
 where d.review_status = 'approved'
 order by d.published_at desc nulls last, d.created_at desc
 limit :limit
"""

# One user's notifications (runs as `authenticated`: RLS also restricts rows to this user).
MY_NOTIFICATIONS = """
select h.id::text                              as id,
       h.notification_type                     as notification_type,
       h.subject                               as subject,
       h.status                                as status,
       h.created_at                            as created_at,
       h.sent_at                               as sent_at,
       a.disease                               as disease,
       coalesce(g.region_name, g.country_name) as geography
  from public.notification_history h
  left join public.analysis_results a on a.id = h.analysis_result_id
  left join public.geographies g on g.id = a.geography_id
 where h.user_id = cast(:user_id as uuid)
 order by h.created_at desc, h.id desc
 limit :limit
"""


# --- Series explorer (/api/series, /api/series/points, /api/heatmap, /api/completeness) -----
#
# A SERIES is one source x geography x disease x pathogen x indicator x stream x unit. Only
# points of one series are ever drawn as one line; values from different sources, pathogens,
# streams or units are never merged. All of these run as anon/authenticated, so RLS hides
# restricted sources (migration 0014) from everyone but administrators.

_SERIES_FROM = """
  from public.observations o
  join public.data_sources s on s.id = o.data_source_id
  join public.geographies g on g.id = o.geography_id
"""

SERIES_CATALOG = (
    """
select s.slug                              as source_slug,
       s.name                              as source_name,
       s.publisher                         as source_publisher,
       s.source_url                        as source_page_url,
       s.access_level                      as source_access,
       s.reporting_frequency               as reporting_frequency,
       g.id::text                          as geography_id,
       g.country_code                      as country_code,
       g.country_name                      as country_name,
       g.region_name                       as region_name,
       g.admin_level                       as geographic_resolution,
       o.disease                           as disease,
       o.pathogen                          as pathogen,
       o.indicator                         as indicator,
       o.indicator_type                    as indicator_type,
       o.surveillance_stream               as surveillance_stream,
       o.unit                              as unit,
       count(*)                            as n_rows,
       count(o.value_numeric)              as n_values,
       count(*) filter (where o.data_status = 'missing')        as n_missing,
       count(*) filter (where cardinality(o.quality_flags) > 0) as n_flagged,
       min(o.reporting_period_start)       as first_period_start,
       max(o.reporting_period_end)         as last_period_end,
       max(o.retrieved_at)                 as last_retrieved_at
"""
    + _SERIES_FROM
    + """ where (cast(:disease as text) is null or o.disease = :disease)
   and (cast(:source as text) is null or s.slug = :source)
   and (cast(:country as text) is null or g.country_code = :country)
   and (cast(:indicator as text) is null or o.indicator = :indicator)
   and (cast(:geography_id as text) is null or g.id = cast(:geography_id as uuid))
 group by s.slug, s.name, s.publisher, s.source_url, s.access_level, s.reporting_frequency,
          g.id, o.disease, o.pathogen, o.indicator, o.indicator_type, o.surveillance_stream,
          o.unit
 order by count(*) desc, s.slug, o.disease, o.indicator, o.pathogen nulls first,
          o.surveillance_stream
 limit 500
"""
)

_ONE_SERIES = """ where s.slug = :source
   and g.id = cast(:geography_id as uuid)
   and o.disease = :disease
   and o.pathogen is not distinct from cast(:pathogen as text)
   and o.indicator = :indicator
   and o.surveillance_stream is not distinct from cast(:stream as text)
   and o.unit is not distinct from cast(:unit as text)
   and (cast(:date_from as date) is null or o.reporting_period_end >= :date_from)
   and (cast(:date_to as date) is null or o.reporting_period_start <= :date_to)
"""

SERIES_DATA = (
    """
select o.id::text                           as observation_id,
       o.reporting_period_start             as period_start,
       o.reporting_period_end               as period_end,
       o.value_numeric                      as value,
       o.numerator                          as numerator,
       o.denominator                        as denominator,
       o.data_status                        as data_status,
       array_to_json(o.quality_flags)::text as quality_flags,
       o.published_at                       as published_at,
       o.retrieved_at                       as retrieved_at,
       o.source_url                         as source_url,
       (o.metadata_json -> 'non_reporting_provinces')::text as non_reporting_provinces
"""
    + _SERIES_FROM
    + _ONE_SERIES
    + """ order by o.reporting_period_start
 limit :limit
"""
)

# One source x geography x indicator x stream x unit, every disease/pathogen: rows of a heatmap
# (and, at one period, a like-for-like bar comparison).
HEATMAP = (
    """
select o.disease                as disease,
       o.pathogen               as pathogen,
       o.reporting_period_start as period_start,
       o.reporting_period_end   as period_end,
       o.value_numeric          as value,
       o.data_status            as data_status
"""
    + _SERIES_FROM
    + """ where s.slug = :source
   and g.id = cast(:geography_id as uuid)
   and o.indicator = :indicator
   and o.surveillance_stream is not distinct from cast(:stream as text)
   and o.unit is not distinct from cast(:unit as text)
   and (cast(:date_from as date) is null or o.reporting_period_end >= :date_from)
   and (cast(:date_to as date) is null or o.reporting_period_start <= :date_to)
 order by o.disease, o.pathogen nulls first, o.reporting_period_start
 limit 20000
"""
)

# Per reporting period: which provinces reported (only sources that record it, e.g. NIH Table 1).
PROVINCE_REPORTING = (
    """
select o.reporting_period_start as period_start,
       o.reporting_period_end   as period_end,
       max((o.metadata_json -> 'reporting_provinces')::text)     as reporting_provinces,
       max((o.metadata_json -> 'non_reporting_provinces')::text) as non_reporting_provinces,
       count(*)                 as n_rows
"""
    + _SERIES_FROM
    + """ where s.slug = :source
   and g.id = cast(:geography_id as uuid)
   and o.metadata_json ? 'reporting_provinces'
 group by o.reporting_period_start, o.reporting_period_end
 order by o.reporting_period_start
"""
)

# Names of sources the assistant may not use (shown to users so a gap is explained, not hidden).
RESTRICTED_SOURCES = """
select s.name as name from public.data_sources s where s.access_level = 'restricted' order by s.name
"""

# Whether the caller of a viewer connection is an administrator (public.is_admin() answers for
# auth.uid() only; anon -> false). Used to decide what metadata derived from restricted data to show.
VIEWER_IS_ADMIN = """
select coalesce(public.is_admin(), false) as is_admin
"""
