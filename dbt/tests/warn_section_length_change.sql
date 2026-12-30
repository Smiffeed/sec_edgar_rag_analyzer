-- Warning: a Section that can be scored is more than max_length_ratio times longer or shorter than its Predecessor Section.
{{ config(severity='warn') }}

select change.accession_number, change.section_id, current_section.word_count, predecessor_section.word_count as predecessor_word_count
from {{ ref('stg_section_changes') }} as change
inner join {{ ref('stg_section_quality') }} as current_section
    on current_section.accession_number = change.accession_number and current_section.section_id = change.section_id
inner join {{ ref('stg_section_quality') }} as predecessor_section
    on predecessor_section.accession_number = change.predecessor_accession_number
    and predecessor_section.section_id = change.section_id
where change.not_comparable_reason is null
    and greatest(current_section.word_count, predecessor_section.word_count)
        > {{ var('max_length_ratio') }} * least(current_section.word_count, predecessor_section.word_count)
