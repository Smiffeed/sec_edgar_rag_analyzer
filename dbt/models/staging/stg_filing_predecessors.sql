-- One row per Filing that can be compared, with its Predecessor's accession number (null when it has none).
-- Of several originals for one period only the earliest filed counts, then the lowest accession number;
-- the others have no row here, so they have no Section Changes and are never a Predecessor.
with ranked as (
    select
        *,
        row_number() over (
            partition by comparison_key order by filing_date, accession_number
        ) as period_rank
    from {{ ref('stg_comparable_filings') }}
),

counted as (
    select * from ranked where comparison_key is null or period_rank = 1
)

select
    filing.accession_number,
    filing.form,
    predecessor.accession_number as predecessor_accession_number
from counted as filing
left join counted as predecessor
    on predecessor.cik = filing.cik
    and predecessor.form = filing.form
    and predecessor.fiscal_period = filing.fiscal_period
    and predecessor.fiscal_year = filing.fiscal_year - 1
