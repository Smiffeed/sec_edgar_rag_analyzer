-- Share of failed Filings, in percent, over all Filings in the database that were extracted or failed (no notion of a run
-- yet). The result is that share rounded up (a test result is a whole number), so it is above a whole limit exactly when the
-- share is: it warns above warn_failed_filings_percent, in every case, and errors above error_failed_filings_percent only when
-- at least error_min_failed_filings Filings failed (a small database stays a warning). With fewer failed Filings the share is
-- capped at the whole number at or below the error limit (a decimal limit too), so it can warn but never stop. An error stops the models that depend on stg_filing_quality in
-- the same `dbt build`.
{{ config(
    severity='error',
    fail_calc='coalesce(ceil(max(failed_percent))::int, 0)',
    warn_if='> ' ~ var('warn_failed_filings_percent'),
    error_if='> ' ~ var('error_failed_filings_percent'),
) }}

with counted as (
    select count(*) filter (where status = 'failed') as failed, count(*) as total
    from {{ ref('stg_filing_quality') }}
    where status <> 'not extracted'
)

select
    case
        when failed >= {{ var('error_min_failed_filings') }} then 100.0 * failed / total
        else least(100.0 * failed / total, floor({{ var('error_failed_filings_percent') }}))
    end as failed_percent
from counted
where total > 0
