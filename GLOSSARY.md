# SEC Filing Change Monitor

Tracks how companies' SEC filings change from one period to the next, so analysts see what moved without rereading every filing, and so the amount of change can be tested as a market signal.

## Filings

**Filing**:
One original 10-K or 10-Q submitted to the SEC by a company, identified by its accession number. A 10-K405 (an annual report variant used until 2002) counts as a 10-K. Amendments and transition reports are not Filings.
_Avoid_: Document, report, submission

**Section**:
A numbered Item within a Filing, such as Item 1A Risk Factors or Item 7 MD&A.
_Avoid_: Chunk, part, paragraph

**Predecessor**:
The Filing of the same form type from the same company covering the same fiscal period one year earlier (a Q2 10-Q's Predecessor is the prior year's Q2 10-Q).
_Avoid_: Prior filing, last year's filing

## Change

**Section Change**:
The comparison of a Section against the same Section in its Predecessor.
_Avoid_: Diff, delta

**Change Score**:
A 0-1 measure of how much a Section's text differs from the same Section in its Predecessor, based on text alone.
_Avoid_: Similarity, distance

**Not comparable**:
A Section Change that gets no Change Score: the Section is new or dropped, the Filing has no Predecessor, the Section only points to another document, or the Section or its Predecessor Section failed a data quality check.
_Avoid_: N/A, skipped

**Noteworthy**:
A Section Change that an analyst would want to be told about. A Change Alert is the system's guess that a Section Change is Noteworthy.
_Avoid_: Material, significant, important

**Change Alert**:
A Section Change, for a Filing in the Enrichment Scope, that has a high enough Change Score and enough changed text (added, removed or reworded); it carries a summary and one to three categories of what changed.
_Avoid_: Notification, flag

## Coverage

**Universe**:
The set of companies whose Filings have been ingested; any SEC filer and any year can be added on demand.
_Avoid_: Dataset, index

**Enrichment Scope**:
The part of the Universe that can raise Change Alerts: Watchlist companies plus a fixed development set, from a chosen start year. Filings outside it still get Change Scores.
_Avoid_: Alert tier, coverage

**Watchlist**:
The companies an analyst chooses to receive Change Alerts for.
_Avoid_: Portfolio, coverage list
