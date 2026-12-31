-- One row per Section Change with a current Change Score. passes_alert_gate: can be scored, score at or above
-- the score_threshold of its Section id (seed scored_sections), and changed words (the sum of raw.passages.word_count) at or above min_changed_words. Only passages with the input_hash of
-- the current Change Score count: input_hash is the hash of the same pair of Section texts in both raw tables.
-- A Change Score is current only when it was made for the Predecessor dbt gives now and its input_hash is the hash of the
-- Section texts now in raw.sections, both sides; otherwise it is stale and has no row (like a score for an older Predecessor).
-- in_enrichment_scope: the Filing is inside the Enrichment Scope (stg_enrichment_filings); a row outside is listed and never passes.
-- A row whose text is missing on one side (new or dropped Section) has no hash to compare; it is Not comparable and never passes.
-- The hash below must stay equal to `input_hash` in src/section_changes/common.py: SHA-256 over each text's 8-byte big-endian
-- length in bytes followed by its UTF-8 bytes (a test with an emoji and an accented letter fails when they differ).
with passage_words as (
    select accession_number, section_id, input_hash, sum(word_count) as changed_words
    from {{ source('raw', 'passages') }}
    group by accession_number, section_id, input_hash
),

scored as (
    select
        change.accession_number,
        change.section_id,
        change.predecessor_accession_number,
        change.not_comparable_reason,
        score.change_score,
        score.input_hash,
        scope.accession_number is not null as in_enrichment_scope,
        scored_section.score_threshold,
        coalesce(passage_words.changed_words, 0) as changed_words
    from {{ ref('stg_section_changes') }} as change
    inner join {{ source('raw', 'change_scores') }} as score
        on score.accession_number = change.accession_number
        and score.section_id = change.section_id
        and score.predecessor_accession_number = change.predecessor_accession_number
    inner join {{ ref('scored_sections') }} as scored_section on scored_section.section_id = change.section_id
    left join {{ ref('stg_enrichment_filings') }} as scope on scope.accession_number = change.accession_number
    left join {{ source('raw', 'sections') }} as current_section
        on current_section.accession_number = change.accession_number
        and current_section.section_id = change.section_id
    left join {{ source('raw', 'sections') }} as predecessor_section
        on predecessor_section.accession_number = change.predecessor_accession_number
        and predecessor_section.section_id = change.section_id
    left join passage_words
        on passage_words.accession_number = change.accession_number
        and passage_words.section_id = change.section_id
        and passage_words.input_hash = score.input_hash
    where current_section.text is null
        or predecessor_section.text is null
        or score.input_hash = encode(sha256(
            int8send(octet_length(convert_to(current_section.text, 'UTF8'))::int8) || convert_to(current_section.text, 'UTF8')
            || int8send(octet_length(convert_to(predecessor_section.text, 'UTF8'))::int8)
            || convert_to(predecessor_section.text, 'UTF8')
        ), 'hex')
)

select
    *,
    not_comparable_reason is null
        and in_enrichment_scope
        and change_score >= cast(score_threshold as double precision)
        and changed_words >= {{ var('min_changed_words') }} as passes_alert_gate
from scored
