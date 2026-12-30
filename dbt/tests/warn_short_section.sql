-- Warning: a Section that passed, is no pointer and has fewer words than min_section_words (it is still scored).
{{ config(severity='warn') }}

select accession_number, section_id, word_count
from {{ ref('stg_section_quality') }}
where passed and not is_pointer and word_count < {{ var('min_section_words') }}
