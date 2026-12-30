-- Warning: a scored Section of the Predecessor is missing from a Filing that passed (it stays a dropped Section).
{{ config(severity='warn') }}

select change.accession_number, change.section_id
from {{ ref('stg_section_changes') }} as change
inner join {{ ref('stg_filing_quality') }} as quality on quality.accession_number = change.accession_number
where change.not_comparable_reason = 'dropped Section' and quality.status = 'passed'
