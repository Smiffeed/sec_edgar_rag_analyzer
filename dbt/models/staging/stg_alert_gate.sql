-- One row per Section Change with a current Change Score. passes_alert_gate: can be scored, score at or above
-- score_threshold, and added + modified words at or above min_changed_words.
with passage_words as (
    select accession_number, section_id, sum(word_count) as changed_words
    from {{ source('raw', 'passages') }}
    group by accession_number, section_id
),

scored as (
    select
        change.accession_number,
        change.section_id,
        change.predecessor_accession_number,
        change.not_comparable_reason,
        score.change_score,
        coalesce(passage_words.changed_words, 0) as changed_words
    from {{ ref('stg_section_changes') }} as change
    inner join {{ source('raw', 'change_scores') }} as score
        on score.accession_number = change.accession_number
        and score.section_id = change.section_id
        and score.predecessor_accession_number = change.predecessor_accession_number
    left join passage_words
        on passage_words.accession_number = change.accession_number
        and passage_words.section_id = change.section_id
)

select
    *,
    not_comparable_reason is null
        and change_score >= cast({{ var('score_threshold') }} as double precision)
        and changed_words >= {{ var('min_changed_words') }} as passes_alert_gate
from scored
