-- The current LLM result of each Section Change, an alert or a rejection, with its reason and its cost. Python writes down which
-- result is the latest (raw.llm_current: the cache key and the input_hash of the Change Score it was made for), because only
-- Python knows the prompt; raw.llm_results keeps every paid result. A result is current only when that input_hash is the one of
-- the current Change Score in stg_alert_gate, so a changed text drops the old result until it is annotated again.
select
    latest.accession_number,
    latest.section_id,
    result.result ->> 'type' as kind,
    result.result ->> 'summary' as summary,
    case
        when result.result ->> 'type' = 'alert' then array(
            select category.value
            from jsonb_array_elements_text(result.result -> 'categories') with ordinality as category(value, position)
            order by category.position
        )
    end as categories,
    result.result ->> 'reason' as reason,
    result.result ->> 'model_id' as model_id,
    result.cost_usd,
    result.input_truncated
from {{ source('raw', 'llm_current') }} as latest
inner join {{ source('raw', 'llm_results') }} as result
    on result.accession_number = latest.accession_number
    and result.section_id = latest.section_id
    and result.prompt_hash = latest.prompt_hash
    and result.model_id = latest.model_id
    and result.input_truncated = latest.input_truncated
inner join {{ ref('stg_alert_gate') }} as gate
    on gate.accession_number = latest.accession_number
    and gate.section_id = latest.section_id
    and gate.input_hash = latest.input_hash
