select
    accession_number,
    cik,
    form as form_as_filed,
    fiscal_year,
    fiscal_period,
    filing_date,
    accepted_at,
    raw_file_path,
    file_hash,
    source_url,
    fetched_at,
    quality_flags
from {{ source('raw', 'filings') }}
