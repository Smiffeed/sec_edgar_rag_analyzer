-- One row per Change Alert: a Section Change that passes the alert gate now (inside the Enrichment Scope, score and changed
-- words at their limits) and whose current result is an alert. A rejected reply is no alert; stg_annotation_results lists it.
select
    gate.accession_number,
    filing.cik,
    scope.company,
    filing.form,
    filing.fiscal_year,
    filing.fiscal_period,
    filing.filing_date,
    source.source_url,
    gate.section_id,
    gate.change_score,
    gate.changed_words,
    result.summary,
    result.categories,
    result.model_id,
    result.cost_usd,
    result.input_truncated
from {{ ref('stg_alert_gate') }} as gate
inner join {{ ref('stg_annotation_results') }} as result
    on result.accession_number = gate.accession_number and result.section_id = gate.section_id and result.kind = 'alert'
inner join {{ ref('stg_comparable_filings') }} as filing on filing.accession_number = gate.accession_number
inner join {{ ref('stg_filings') }} as source on source.accession_number = gate.accession_number
inner join {{ ref('stg_enrichment_filings') }} as scope on scope.accession_number = gate.accession_number
where gate.passes_alert_gate
