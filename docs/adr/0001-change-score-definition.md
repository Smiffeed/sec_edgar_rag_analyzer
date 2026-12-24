# Change Score is year-over-year term-frequency cosine, text only

The Change Score of a Section is `1 - cosine similarity` of the term-frequency vectors of that Section and the same Section in its Predecessor. The Predecessor is the same form type for the same fiscal period one year earlier, not the immediately previous Filing, because quarter-to-quarter 10-Q text differs for seasonal reasons. This is the main measure from Lazy Prices (Cohen, Malloy, Nguyen), pre-registered as the single measure so that Change Alerts and the backtest share one definition of change (the backtest aggregates it to Filing level, as the paper does). It costs nothing and is deterministic.

## Considered Options

- **Embedding similarity**: captures meaning and ignores rewording, but it is model-dependent (a model upgrade silently shifts every score and the backtest) and departs from the paper. Embeddings are used only to align added/removed/modified sentences, never in the score.
- **Jaccard, min-edit, simple diff, or a blend**: kept only as evaluation baselines. Choosing among measures after looking at returns would be p-hacking.
- **XBRL financials in the score**: rejected. The score stays text-only for every year, so Filings before about 2009 (no XBRL) are scored the same way. XBRL shows up only as context on a Change Alert.

## Consequences

- A Section Change gets no score (it is **Not comparable**) when the Section is new or dropped, the Filing has no Predecessor, or the Section only points to another document (for example, Items 7 and 8 in EX-13). New mandatory Items such as 1C in FY2023 therefore raise no alert flood.
- Amendments (10-K/A, 10-Q/A), 10-KT and 10-KSB are never scored and never act as a Predecessor. 10-K405 counts as a 10-K.
- Changing the measure or the Predecessor rule invalidates the evaluation labels and the backtest, and requires a new ADR.
