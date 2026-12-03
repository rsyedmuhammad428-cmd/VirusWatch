-- 0013: record the actual licence / permission status found for each source (reviewed 2026-11-13).
--
-- terms_verified_at is deliberately NOT set for any source: it means "terms reviewed and use is
-- permitted", and that is not established for any source below. The review outcome is recorded
-- in the new licence_review_status column instead, and allow_public_export stays false.

alter table public.data_sources
  add column if not exists licence_review_status text not null default 'not_reviewed'
    check (licence_review_status in (
      'not_reviewed',          -- nobody has read the publisher's terms yet
      'no_terms_found',        -- terms were looked for; the publisher states none
      'restricted',            -- terms exist and limit what VirusWatch does (see notes)
      'permission_required',   -- written permission from the publisher is needed
      'permitted'              -- terms read and VirusWatch's use is covered
    )),
  add column if not exists licence_reviewed_at timestamptz,
  add column if not exists licence_review_notes text;

-- WHO FluNet. Sources read on 2026-11-13: https://www.who.int/tools/flunet (names no licence),
-- https://www.who.int/about/policies/publishing/data-policy/terms-and-conditions (dataset terms),
-- https://www.who.int/about/policies/publishing/copyright (CC BY-NC-SA 3.0 IGO, publications only).
update public.data_sources
   set license_name = 'WHO Terms and conditions of use for WHO data compilations (not Creative Commons)',
       license_url  = 'https://www.who.int/about/policies/publishing/data-policy/terms-and-conditions',
       licence_review_status = 'restricted',
       licence_reviewed_at = '2026-11-13T00:00:00Z',
       licence_review_notes =
         'Use, reproduction, distribution and display are granted for public health purposes (s.1). '
      || 'Attribution required: WHO, dataset title, year, access date, and the countries that provided '
      || 'the data (s.3). Only minimal alteration to match publication style is allowed; any other '
      || 'modification needs prior written authorization from WHO (s.4) - VirusWatch derives '
      || 'positivity rates, so this needs WHO confirmation. No use with promotion of a commercial '
      || 'enterprise; no sale/transfer to third parties outside the licensed use (s.5). Do not imply '
      || 'WHO endorsement (s.6) or use the WHO name/emblem without written approval (s.7). WHO may '
      || 'amend or terminate the terms. Underlying data come from National Influenza Centres.'
 where slug = 'who_flunet';

-- NIH Pakistan weekly IDSRS bulletins. Read on 2026-11-13: https://www.nih.org.pk/ and
-- https://www.nih.org.pk/phb/weekly-bulletin; /terms-of-use and /disclaimer return HTTP 404.
update public.data_sources
   set license_name = null,
       license_url  = null,
       licence_review_status = 'no_terms_found',
       licence_reviewed_at = '2026-11-13T00:00:00Z',
       licence_review_notes =
         'NIH states no licence, terms of use or disclaimer. The only rights text is a footer line '
      || '"Copyright by @ TECH - NIH" linking nowhere. Reuse and republication are neither permitted '
      || 'nor restricted. Written confirmation from NIH is needed before public redistribution.'
 where slug = 'pk_nih_weekly_bulletin';

-- Expose the review outcome on the freshness view (appended column, as CREATE OR REPLACE needs).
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
  (s.terms_verified_at is not null)                       as terms_verified,
  -- appended in 0013
  s.licence_review_status,
  s.license_name,
  s.license_url
from public.data_sources s;

revoke all on public.source_freshness from public, anon, authenticated;
grant select on public.source_freshness to service_role;
