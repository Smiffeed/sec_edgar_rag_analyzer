-- Warning: a scored Section carries a flag that only warns (see the seed section_quality_flags).
{{ config(severity='warn') }}

select accession_number, section_id, warning_flags
from {{ ref('stg_section_quality') }}
where cardinality(warning_flags) > 0
