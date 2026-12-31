-- The Filings inside the Enrichment Scope: the CIK is in the seed enrichment_scope and the fiscal year is at or above its
-- start_year. A Filing with no fiscal year is outside (the comparison is null). The one place that rule is written: the
-- alignment (stg_section_changes_to_align) and the alert gate (stg_alert_gate) both join this view.
select
    filing.accession_number,
    filing.cik,
    scope.company,
    scope.start_year
from {{ ref('stg_filings') }} as filing
inner join {{ ref('enrichment_scope') }} as scope
    on scope.cik = filing.cik
    and filing.fiscal_year >= scope.start_year
