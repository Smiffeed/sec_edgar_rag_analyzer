-- A flag in raw.sections.quality_flags that the seed section_quality_flags does not list: Python and the seed have drifted apart,
-- and the Section would pass unjudged. Stops a `dbt build` (severity error); `dbt run` runs no test.
{{ config(severity='error') }}

select section.accession_number, section.section_id, flag.flag
from {{ source('raw', 'sections') }} as section
cross join lateral unnest(section.quality_flags) as flag(flag)
left join {{ ref('section_quality_flags') }} as meaning on meaning.flag = flag.flag
where meaning.flag is null
