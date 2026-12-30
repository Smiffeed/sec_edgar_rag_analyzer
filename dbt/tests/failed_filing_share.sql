-- Share of failed Filings, in percent, over all Filings in the database that were extracted or failed (no notion of a run
-- yet). The result is that share rounded up (a test result is a whole number), so it is above a whole limit exactly when the
-- share is: it warns above warn_failed_filings_percent and errors above error_failed_filings_percent, and an error stops the
-- models that depend on stg_filing_quality in the same `dbt build`.
{{ config(
    severity='error',
    fail_calc='coalesce(ceil(max(failed_percent))::int, 0)',
    warn_if='> ' ~ var('warn_failed_filings_percent'),
    error_if='> ' ~ var('error_failed_filings_percent'),
) }}

select 100.0 * count(*) filter (where status = 'failed') / nullif(count(*), 0) as failed_percent
from {{ ref('stg_filing_quality') }}
where status <> 'not extracted'
