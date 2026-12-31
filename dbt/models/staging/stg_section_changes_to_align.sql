-- The Section Changes that go to passage alignment: can be scored, and a current Change Score at or above the score threshold
-- of its Section id (seed scored_sections), for a Filing inside the Enrichment Scope (stg_enrichment_filings).
select
    change.accession_number,
    change.section_id,
    change.predecessor_accession_number,
    score.change_score
from {{ ref('stg_section_changes') }} as change
inner join {{ source('raw', 'change_scores') }} as score
    on score.accession_number = change.accession_number
    and score.section_id = change.section_id
    and score.predecessor_accession_number = change.predecessor_accession_number
inner join {{ ref('scored_sections') }} as scored on scored.section_id = change.section_id
inner join {{ ref('stg_enrichment_filings') }} as scope on scope.accession_number = change.accession_number
where change.not_comparable_reason is null
    and score.change_score >= cast(scored.score_threshold as double precision)
