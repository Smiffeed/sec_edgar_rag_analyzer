-- One row per Section Change: the current Filing's accession number plus the Section id. Only Sections of
-- the scored set take part. not_comparable_reason is null when the Section can be scored; else the first
-- that applies: no Predecessor, failed quality check, new Section / dropped Section, pointer Section.
-- failed quality check: the current Filing failed, or the Section or its Predecessor Section failed, or the Section is
-- missing on the Predecessor side and that Filing failed. A good Section of a failed Predecessor is still compared.
with current_sections as (
    select
        filing.accession_number, filing.predecessor_accession_number, section.section_id, section.is_pointer, quality.passed
    from {{ ref('stg_filing_predecessors') }} as filing
    inner join {{ ref('scored_sections') }} as scored on scored.form = filing.form
    inner join {{ source('raw', 'sections') }} as section
        on section.accession_number = filing.accession_number and section.section_id = scored.section_id
    inner join {{ ref('stg_section_quality') }} as quality
        on quality.accession_number = section.accession_number and quality.section_id = section.section_id
),

predecessor_sections as (
    select filing.accession_number, section.section_id, section.is_pointer, quality.passed
    from {{ ref('stg_filing_predecessors') }} as filing
    inner join {{ ref('scored_sections') }} as scored on scored.form = filing.form
    inner join {{ source('raw', 'sections') }} as section
        on section.accession_number = filing.predecessor_accession_number and section.section_id = scored.section_id
    inner join {{ ref('stg_section_quality') }} as quality
        on quality.accession_number = section.accession_number and quality.section_id = section.section_id
),

paired as (
    select
        coalesce(current_sections.accession_number, predecessor_sections.accession_number) as accession_number,
        coalesce(current_sections.section_id, predecessor_sections.section_id) as section_id,
        current_sections.section_id is null as is_dropped,
        predecessor_sections.section_id is null as is_new,
        coalesce(current_sections.is_pointer, false) or coalesce(predecessor_sections.is_pointer, false) as is_pointer,
        not coalesce(current_sections.passed, true) or not coalesce(predecessor_sections.passed, true) as section_failed
    from current_sections
    full outer join predecessor_sections
        on predecessor_sections.accession_number = current_sections.accession_number
        and predecessor_sections.section_id = current_sections.section_id
)

select
    paired.accession_number,
    paired.section_id,
    filing.predecessor_accession_number,
    case
        when filing.predecessor_accession_number is null then 'no Predecessor'
        when current_quality.status = 'failed' or paired.section_failed
            or (paired.is_new and predecessor_quality.status = 'failed') then 'failed quality check'
        when paired.is_new then 'new Section'
        when paired.is_dropped then 'dropped Section'
        when paired.is_pointer then 'pointer Section'
    end as not_comparable_reason
from paired
inner join {{ ref('stg_filing_predecessors') }} as filing on filing.accession_number = paired.accession_number
inner join {{ ref('stg_filing_quality') }} as current_quality on current_quality.accession_number = filing.accession_number
left join {{ ref('stg_filing_quality') }} as predecessor_quality
    on predecessor_quality.accession_number = filing.predecessor_accession_number
