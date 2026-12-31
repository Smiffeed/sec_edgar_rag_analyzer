-- A category in the mart that the seed alert_categories does not list: Python (CATEGORIES in src/engine/alert_annotation.py) and the
-- seed have drifted apart. Stops a `dbt build` (severity error), like section_flags_known.
{{ config(severity='error') }}

select alert.accession_number, alert.section_id, category.value
from {{ ref('change_alerts') }} as alert
cross join lateral unnest(alert.categories) as category(value)
left join {{ ref('alert_categories') }} as known on known.category = category.value
where known.category is null
