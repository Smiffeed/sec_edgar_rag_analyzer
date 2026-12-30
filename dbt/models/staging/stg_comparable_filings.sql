-- Filings that can be compared: only 10-K, 10-K405 (counted as 10-K) and 10-Q. Amendments, 10-KT,
-- 10-KSB and every other form are left out, so they never pair and never act as a Predecessor.
select
    accession_number,
    cik,
    case when form_as_filed = '10-K405' then '10-K' else form_as_filed end as form,
    fiscal_year,
    fiscal_period,
    filing_date,
    -- null when the fiscal year or period is unknown: such a Filing has no Predecessor and clashes with none
    case
        when fiscal_year is not null and fiscal_period is not null
        then cik || '/' || case when form_as_filed = '10-K405' then '10-K' else form_as_filed end
             || '/' || fiscal_year || '/' || fiscal_period
    end as comparison_key
from {{ ref('stg_filings') }}
where form_as_filed in ('10-K', '10-K405', '10-Q')
