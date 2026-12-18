# SEC Filing Change Monitor

Tracks how companies' SEC filings change from one period to the next, so analysts see what moved without rereading every filing, and so the amount of change can be tested as a market signal.

## Filings

**Filing**:
One 10-K or 10-Q submitted to the SEC by a company, identified by its accession number.
_Avoid_: Document, report, submission

**Section**:
A numbered Item within a Filing, such as Item 1A Risk Factors or Item 7 MD&A.
_Avoid_: Chunk, part, paragraph

**Predecessor**:
The previous Filing of the same form type from the same company.
_Avoid_: Prior filing, last year's filing

## Change

**Section Change**:
The comparison of a Section against the same Section in its Predecessor.
_Avoid_: Diff, delta

**Change Score**:
A 0-1 measure of how much a Section Change differs from no change at all.
_Avoid_: Similarity, distance

**Change Alert**:
A Section Change whose Change Score crosses the alert threshold, carrying a summary and category of what changed.
_Avoid_: Notification, flag

## Coverage

**Universe**:
The set of companies whose Filings have been ingested; any SEC filer and any year can be added on demand.
_Avoid_: Dataset, index

**Watchlist**:
The companies an analyst chooses to receive Change Alerts for.
_Avoid_: Portfolio, coverage list
