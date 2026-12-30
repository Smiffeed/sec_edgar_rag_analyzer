-- One row per Filing that can be compared (as in stg_filing_predecessors): its status, why it failed, and how many of its
-- scored Sections were found, passed and failed. 'not extracted' = no Section and no extraction_failed flag yet.
with counted as (
    select
        filing.accession_number,
        filing.form,
        'extraction_failed' = any(source.quality_flags) as extraction_failed,
        exists (
            select 1 from {{ source('raw', 'sections') }} as section where section.accession_number = filing.accession_number
        ) as has_sections,
        coalesce(count(quality.section_id), 0) as scored_sections_found,
        coalesce(count(*) filter (where quality.passed), 0) as scored_sections_passed,
        coalesce(count(*) filter (where not quality.passed), 0) as scored_sections_failed,
        coalesce(bool_or(quality.section_id in ('10-K/1', '10-K/7')), false) as has_item_1_or_7
    from {{ ref('stg_filing_predecessors') }} as filing
    inner join {{ ref('stg_filings') }} as source on source.accession_number = filing.accession_number
    left join {{ ref('stg_section_quality') }} as quality on quality.accession_number = filing.accession_number
    group by filing.accession_number, filing.form, source.quality_flags
),

reasons as (
    select
        *,
        array_remove(array[
            case when extraction_failed then 'extraction failed' end,
            case when has_sections and scored_sections_passed < {{ var('min_passed_sections') }}
                then 'too few scored Sections passed' end,
            case when has_sections and form = '10-K' and not has_item_1_or_7 then 'no Item 1 or Item 7 found' end
        ], null) as failure_reasons
    from counted
)

select
    accession_number,
    form,
    case
        when cardinality(failure_reasons) > 0 then 'failed'
        when not has_sections then 'not extracted'
        else 'passed'
    end as status,
    failure_reasons,
    scored_sections_found,
    scored_sections_passed,
    scored_sections_failed
from reasons
