-- 0012: automatic, scheduled source fetching + honest freshness reporting.
--
-- Adds per-source scheduling state to data_sources and extends source_freshness so the API can
-- show, per source: the publisher's reporting frequency, the last successful fetch, the last
-- attempt, the next scheduled check and the latest REPORTING PERIOD actually held (never "now").
--
-- Additive only: no column is dropped, no existing view column changes name or type.

alter table public.data_sources
  -- How often the PUBLISHER releases new data (not how often we poll). NULL = not verified.
  add column if not exists reporting_frequency text
    check (reporting_frequency in ('daily', 'weekly', 'monthly', 'irregular', 'static')),
  -- How often the scheduler checks the source. NULL = never fetched automatically.
  -- Unchanged downloads are detected by checksum and skipped, so checking more often than the
  -- publisher releases costs one small request and writes nothing.
  add column if not exists fetch_interval_minutes integer
    check (fetch_interval_minutes is null or fetch_interval_minutes >= 15),
  -- When the scheduler will next check this source. Also used as a lease: claiming a due source
  -- moves this forward first, so two workers never fetch the same source at the same time.
  add column if not exists next_fetch_at timestamptz,
  -- Failed scheduled/manual runs since the last success; drives retry backoff.
  add column if not exists consecutive_failures integer not null default 0
    check (consecutive_failures >= 0);

create index if not exists data_sources_due_idx
  on public.data_sources (next_fetch_at)
  where enabled and fetch_interval_minutes is not null;

-- Cadences below were checked against each publisher on 2026-11-13.
--   who_flunet: WHO states FluNet country data is updated weekly. The CSV endpoint
--     (xmart-api-public.who.int/FLUMART/VIW_FNT) was fetched successfully on 2026-11-13
--     (329 rows for PAK+USA, 0 rejected, latest week ending 2026-11-08). Checked every 12 hours.
--   pk_nih_weekly_bulletin: NIH lists every IDSRS weekly bulletin PDF on
--     https://www.nih.org.pk/phb/weekly-bulletin (Week 42, 2026 was the newest on 2026-11-13).
--     Checked every 12 hours; only the newest bulletins are downloaded.
--   cdc_fluview: CDC FluView is weekly, but the gis.cdc.gov download endpoint returned HTTP 404 on
--     2026-11-13, so data is still loaded from files downloaded by a person (not scheduled).
--   cdc_nwss: CDC's Socrata dataset j9g8-acpt is reachable and updated, but no connector exists:
--     it is per-sample site data whose national aggregation needs a methodology decision.
--   pk_kp_idsr_district_panel: a fixed, pre-compiled research panel; it does not update.
update public.data_sources
   set reporting_frequency = 'weekly',
       fetch_interval_minutes = 720,
       enabled = true,
       next_fetch_at = coalesce(next_fetch_at, now())
 where slug = 'who_flunet';

update public.data_sources
   set reporting_frequency = 'weekly',
       update_cadence = 'weekly (IDSRS bulletin PDFs listed on the NIH weekly-bulletin page)',
       source_type = 'pdf_bulletin',
       fetch_interval_minutes = 720,
       enabled = true,
       next_fetch_at = coalesce(next_fetch_at, now())
 where slug = 'pk_nih_weekly_bulletin';

update public.data_sources
   set reporting_frequency = 'weekly',
       update_cadence = coalesce(update_cadence, 'weekly (CDC FluView)'),
       fetch_interval_minutes = null
 where slug = 'cdc_fluview';

update public.data_sources
   set reporting_frequency = 'weekly',
       update_cadence = coalesce(update_cadence, 'weekly (CDC NWSS)'),
       fetch_interval_minutes = null
 where slug = 'cdc_nwss';

update public.data_sources
   set reporting_frequency = 'static',
       update_cadence = coalesce(update_cadence, 'static research panel (does not update)'),
       fetch_interval_minutes = null
 where slug = 'pk_kp_idsr_district_panel';

-- Rebuild the freshness view. Existing columns keep their names/types/order (only their
-- definitions are corrected to ignore dry runs, which roll back their data); new columns are
-- appended at the end, as CREATE OR REPLACE VIEW requires.
create or replace view public.source_freshness
with (security_invoker = true) as
select
  s.id   as data_source_id,
  s.slug,
  s.name,
  s.enabled,
  s.update_cadence,
  (select max(r.completed_at) from public.ingestion_runs r
     where r.data_source_id = s.id and r.status in ('succeeded', 'partial', 'skipped_unchanged')
       and not r.dry_run)                                 as last_successful_run_at,
  (select r.status from public.ingestion_runs r
     where r.data_source_id = s.id and not r.dry_run
     order by r.started_at desc limit 1)                  as last_run_status,
  (select max(o.reporting_period_end) from public.observations o
     where o.data_source_id = s.id)                       as latest_reporting_period_end,
  (select max(o.published_at) from public.observations o
     where o.data_source_id = s.id)                       as latest_published_at,
  (select max(o.retrieved_at) from public.observations o
     where o.data_source_id = s.id)                       as latest_retrieved_at,
  -- appended in 0012
  s.reporting_frequency,
  s.fetch_interval_minutes,
  s.next_fetch_at,
  s.consecutive_failures,
  (select max(r.started_at) from public.ingestion_runs r
     where r.data_source_id = s.id and not r.dry_run)     as last_attempt_at,
  (select max(r.source_published_at) from public.ingestion_runs r
     where r.data_source_id = s.id and not r.dry_run
       and r.status in ('succeeded', 'partial', 'skipped_unchanged'))
                                                          as latest_source_published_at,
  (select count(*) from public.observations o
     where o.data_source_id = s.id)                       as observation_count,
  s.publisher,
  s.source_url,
  (s.terms_verified_at is not null)                       as terms_verified
from public.data_sources s;

revoke all on public.source_freshness from public, anon, authenticated;
grant select on public.source_freshness to service_role;
