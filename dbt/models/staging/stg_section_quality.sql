-- One row per scored Section found in raw.sections: its failing flags and warning flags (what each flag means is in the
-- seed section_quality_flags) and whether it passed: no failing flag and more than 0 words. A pointer Section can pass.
select
    section.accession_number,
    section.section_id,
    section.word_count,
    section.is_pointer,
    array(
        select flag.flag from unnest(section.quality_flags) as flag(flag)
        inner join {{ ref('section_quality_flags') }} as meaning on meaning.flag = flag.flag and meaning.outcome = 'fail'
    ) as failing_flags,
    array(
        select flag.flag from unnest(section.quality_flags) as flag(flag)
        inner join {{ ref('section_quality_flags') }} as meaning on meaning.flag = flag.flag and meaning.outcome = 'warn'
    ) as warning_flags,
    section.word_count > 0 and not exists (
        select 1 from unnest(section.quality_flags) as flag(flag)
        inner join {{ ref('section_quality_flags') }} as meaning on meaning.flag = flag.flag and meaning.outcome = 'fail'
    ) as passed
from {{ source('raw', 'sections') }} as section
inner join {{ ref('scored_sections') }} as scored on scored.section_id = section.section_id
