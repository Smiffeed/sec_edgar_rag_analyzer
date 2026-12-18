# Lazy Prices method, free price data and survivorship-free index membership

Research for issue #3 (blocks #8). Researched 2026-12-18. Throwaway branch `research/lazy-prices`, never merged.

Evidence tags: **[paper]** read in the full text; **[fetched]** fetched or measured by me today from the owner's site or API; **[secondary]** a third-party description; **[unverified]** from memory or not checkable, treat as a lead only.

Vocabulary follows GLOSSARY.md (Filing, Section, Predecessor, Change Score). It was not available in this worktree, so term usage was not checked against it.

## 1. What Lazy Prices computed

Source: Cohen, Malloy, Nguyen, "Lazy Prices", Journal of Finance 75(3), 1371-1415 (2020). DOI https://doi.org/10.1111/jofi.12885. I could not reach the NBER (403), SSRN (403) or Wiley (403) PDFs. I read the author's accepted manuscript, "This Draft: March 7, 2019", from Harvard DASH: https://dash.harvard.edu/entities/publication/576a041c-19c4-47d8-b28d-2a5ef079f54f (file `cohen,malloy,nguyen_lazy-prices.pdf`). Page and table numbers below refer to that draft and may differ from the print version. Abstract-level numbers match the JF abstract quoted in search results.

### Sample and text processing [paper, p.11-12]
- All complete 10-K, 10-K405, 10-KSB and 10-Q filings on EDGAR, 1995-2014. Quarterly and annual both count.
- Main text only. They drop tables whose numeric characters exceed 15%, HTML tags, XBRL, exhibits and binaries, following the Loughran-McDonald parse. Sections ("Items") are found with iterated regexes on "Item" + number + title, with many exception rules because labels are inconsistent.
- Returns from CRSP (monthly), book equity and EPS from Compustat, analyst data from I/B/E/S. Sentiment words from the Loughran-McDonald dictionary.

### The four similarity measures [paper, p.12-14]
Term sets/vectors are built over the union of words of the two documents.
1. **Cosine**: dot product of the term-count vectors divided by the product of their Euclidean norms. Uses frequencies.
2. **Jaccard**: |intersection| / |union| of the word sets. Binary, each word counted once.
3. **Minimum edit distance**: smallest number of word-level operations (insert/delete) to turn one document into the other. Their worked example: adding one word gives a small distance; deleting 3 and adding 3 gives a large one. The normalisation to [0,1] is not recoverable from the text extraction.
4. **Simple**: side-by-side diff (Word "Compare Documents" or Unix `diff`). Count of words in changes, additions and deletions, divided by the average size of old and new document, then feature-scaled to [0,1] so 1 means identical.

All four are in [0,1], with 1 meaning identical. Pairwise correlations exceed 0.5 except Simple vs one other measure (0.19) [paper, p.15]. Table I reports mean cosine about 0.87 and MinEdit about 0.39 over 327,130 observations (Jaccard mean not cleanly readable in the extraction).

### Predecessor definition [paper, p.16, fn.18]
Year-over-year, not quarter-over-quarter. A 10-K is compared with last year's 10-K. A 10-Q is compared with the 10-Q of the same quarter in the prior year (seasonality). Appendix Table A-13 says the result is similar with 10-Ks only or 10-Qs only. This differs from the issue's current Predecessor definition ("previous same-form filing"), which for 10-Qs would be the previous quarter. Worth deciding explicitly.

### Which Sections [paper, p.21-22, Table VII, Fig. 8-9]
- Whole-document similarity is the main test. Section-level tests use only the five Items present in both forms: MD&A, Legal Proceedings, Quantitative and Qualitative Disclosures about Market Risk (10-K 7A), Risk Factors (10-K 1A), Other Information.
- MD&A changes the most year over year (lowest average similarity), but the Risk Factors section is the most return-informative.
- The authors call the section results "suggestive but not definitive" (p.22) because they are inconsistent across measures and weightings.
- Risk Factors only exists as a 10-K item since FY2005, so those results cover a much shorter window than the headline 1995-2014 [my inference, check against Table A-1: they re-run it for 2003-2014].

### Portfolio formation and holding [paper, p.16-17, Table II notes]
- Each month, firms with a new 10-K or 10-Q are sorted into quintiles by similarity (Q1 = biggest changers, Q5 = least change). Cutoffs: the text says "prior month's distribution" (p.16) but the table notes say "prior year's distribution". The paper is inconsistent here, so pick one and state it.
- A stock enters the portfolio in the month after the public release of the report, and is held 3 months. Rebalanced monthly, so portfolios overlap (calendar-time, Jegadeesh-Titman style).
- Long Q5 (non-changers), short Q1 (changers). Both equal-weighted and value-weighted (lagged market cap).
- Event-time: returns accrue over 6 months and, per their abstract/intro, out to 18 months, no reversal. No announcement-day effect (Fig. 7-B).

### Factor adjustment [paper, Table II notes]
- "3-factor" = Fama-French market, size, value.
- "5-factor" = those three plus momentum plus **liquidity** (Pastor-Stambaugh style). This is NOT the Fama-French 2015 five-factor model (profitability, investment). Do not mix the two names in the README.

### Headline results [paper, p.4-5, p.17, Table II, Table VII]
| Claim | Number | Where |
|---|---|---|
| L/S value-weighted abnormal return | 34-58 bps/month, up to 7%/yr, t=3.59 | intro p.4, p.17 |
| L/S equal-weighted | 18-45 bps/month; 5-factor alpha 0.27 (t=3.01, Simple) to 0.45 (t=5.46, MinEdit) | p.17, Table II A |
| Short side carries most of it | 5-factor alpha EW: Q1 about -0.06 to -0.15, Q5 about +0.21 to +0.30; event-time shows Q5 alpha reverting to 0 while Q1 persists | p.18, Table II |
| Risk Factors section | up to 188 bps/month 5-factor alpha, t=2.76, over 22%/yr | p.5, p.22 |
| Litigation-language changes | 71 bps/month, 8.5%/yr, t=3.29 | p.5 |
| Changes predict | earnings, profitability, bankruptcies, negative earnings surprises | abstract |
| Sign | 86% of changes carry negative sentiment; the 14% positive ones predict positive returns | p.6 |
| Attention | effect concentrated where few IP addresses open both current and prior filing; weaker where the firm itself draws a comparison to prior years | Tables VIII-IX |

Quant-interview note on the 188 bps: it is the best cell out of (4 measures x 3 return specs x 5 sections x 2 weightings). Their own Table VII shows cosine Risk Factors EW with t about 1.6 and several non-significant cells. The Risk Factors rows also appear in different units (0.01-0.02, apparently decimal fractions) from the other rows (percent), so read them against the text, not the table. Quote the 34-58 bps whole-document range as the robust figure.

### Limits the authors state themselves [paper, p.6]
Entire universe, not only small caps; average changer firm is larger ($3.5B vs $2.5B); modest shorting fees (Table III, values 0.066-0.087 in a column labelled bps; unit unclear); modest turnover. Controls for length, industry, sentiment, special events, stop words.

## 2. Free data to reproduce a credible version

### 2.1 Filings and timestamps (SEC, primary)
- Rate limit 10 requests/second, must declare a User-Agent with contact. https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data [fetched]
- Submissions API `https://data.sec.gov/submissions/CIK##########.json`; bulk `submissions.zip` rebuilt nightly. https://www.sec.gov/search-filings/edgar-application-programming-interfaces [fetched]
- Each filing row has `filingDate`, `reportDate`, `acceptanceDateTime`, `form` [fetched: keys listed from live JSON for CIK 320193, 806085, 1024401].
- **Look-ahead rule**: a submission started after 5:30 p.m. ET gets the next business day's filing date (deemed 6:00 a.m.). Source: EDGAR Filer Manual Vol. II https://www.sec.gov/files/edgar/filermanual/efmvol2.pdf (the PDF returned 403 to my scripted fetch; the rule was quoted via search snippets from sec.gov pages, **[secondary]**). Live example: CIK 806085 has a filing with `filingDate` 2008-02-25 and `acceptanceDateTime` 2008-02-22T22:32 [fetched]. So `filingDate` can be later than the moment the text was public; use `acceptanceDateTime` as the information timestamp.
- **Pre-2002 acceptance times are date-only placeholders.** In the submissions JSON for Apple (CIK 320193, 1994-2015 file) and Enron (CIK 1024401), every filing through 2001 has a time of 04:00/05:00Z (midnight ET), and real times start mid-2002 [fetched, measured today]. Effect: the paper's monthly entry rule (enter the month after release) is fine, but intraday or next-day-open logic is only valid from about 2002.

### 2.2 CIK to ticker over time
- `company_tickers.json`: "ticker, CIK, EDGAR conformed company name associations", periodically updated, with no accuracy or scope guarantee; no historical ticker mapping described. https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data [fetched]. Measured today: 10,344 rows, 7,941 distinct CIKs (multi-class firms repeat), `company_tickers_exchange.json` has the same 10,344 rows [fetched]. It is a **snapshot of today**, so delisted firms are absent.
- The per-CIK submissions JSON has `tickers` and `exchanges` that are empty for delisted issuers (Lehman Brothers Holdings plan trust CIK 806085, Enron CIK 1024401: both empty) [fetched]. It does have `formerNames` with `from`/`to` dates, which is usable for name history but not for ticker history.
- CIKs are permanent and never recycled (SEC page above). Tickers are recycled and change; that is the join hazard, so key everything on CIK and only map to a price-vendor identifier at the edge.
- Practical sources for history: the Wikipedia constituents table has a CIK column for current members (verified in the raw table, e.g. 0001555280 for Zoetis) [fetched]. For past members there is no free authoritative ticker-to-CIK history; expect manual mapping by company name + `formerNames`. OpenFIGI and XBRL `dei:TradingSymbol` (2009+) are possible leads [unverified].

### 2.3 Historical S&P 500 membership (survivorship)
No free source I checked is authoritative. Ranked:

1. **fja05680/sp500** (MIT, 980 stars, last commit 2026-09-07 via `gh api`). https://github.com/fja05680/sp500 [fetched]. Provenance per its README: the 1996-2019 base file came from a download accompanying Andreas Clenow's book *Trading Evolved*; later changes are added by scraping the Wikipedia S&P 500 page. Author's own caveats: "there may be some missing symbols for those first 5 years, but I have no way to independently check it"; count first reaches 494 on 2001-01-16 and stays at or above it; Wikipedia shows "selected" changes only ("You can't reconstruct the past with only the Wikipedia changes mentioned"); a vanished ticker may be a removal or a symbol change; Yahoo keeps only current history so delisted names need a paid source. Treat as a **convenience reconstruction, not point-in-time truth**, and assume it is good from about 2001.
2. **Wikipedia "Historical components of the S&P 500"** (CC BY-SA). https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500 [fetched via raw wikitext]. Its own text says 1,186 components were replaced between 1963 and 2014. I counted dated change rows by year in the table: about 19 rows for 1994-2006 combined and about 136 through 2014, versus roughly 1,186 claimed. So it is **sparse before 2007** and cannot alone rebuild membership for the paper's era. The "List of S&P 500 companies" page carries only current members.
3. **datasets/s-and-p-500-companies**: current constituents only, Wikipedia-derived, CC BY-SA. https://github.com/datasets/s-and-p-500-companies [fetched]. Not usable for survivorship.
4. Authoritative source is S&P Dow Jones Indices (licensed) or CRSP (paid). Not free.

Consequence: a survivorship-free S&P 500 test is credible from roughly 2001 (with fja05680 and its caveats), cleaner from 2007+ when cross-checkable against Wikipedia. Anything claimed for 1996-2000 should be labelled low-confidence.

### 2.4 Prices and total returns
| Source | Findings | Verdict |
|---|---|---|
| Tiingo free | 500 unique symbols/month, 50 req/hour, 1,000/day, 1 GB/month, "30+ years" price history, license "Internal Use Only" (no display/share). https://www.tiingo.com/about/pricing [fetched]. EOD endpoint returns `adjClose`, `divCash`, `splitFactor` https://www.tiingo.com/documentation/end-of-day [fetched]. Delisted coverage **not stated** on either page. | Best split/dividend-adjusted free API; the 500 symbols/month cap means a 1,000+ name history needs several months of pulls. Cannot publish the data. Delisted coverage must be tested before relying on it. |
| Yahoo via yfinance | yfinance README: "intended for research and educational purposes" and "the Yahoo! finance API is intended for personal use only". https://github.com/ranaroussi/yfinance [fetched, secondary for Yahoo terms; Yahoo's own terms URL returned 404]. fja05680 author says Yahoo keeps only current-name history [secondary]. | Fine for the current-survivor prototype only. Not a survivorship-free source. |
| Alpha Vantage | `TIME_SERIES_DAILY_ADJUSTED` is labelled premium on the docs page https://www.alphavantage.co/documentation/ [fetched]; free-tier limits and delisted-listing details were beyond what I could read. | Adjusted daily is paywalled; skip. |
| Stooq bulk | Download page requires JavaScript bot check; could not fetch https://stooq.com/db/h/ . | Unverified; manual download only. |
| Polygon/Massive, Nasdaq Data Link WIKI prices | Pricing page too vague to extract limits; WIKI page 404. | Unverified. Do not plan around them. |
| CRSP | Paid (WRDS). The paper's source. Includes delisting returns. | Not free. |

**I did not find a free source that I could verify has complete delisted-security price history with delisting returns.** This is the main hole. The honest framing is that any free backtest has residual survivorship bias in prices even if membership is point-in-time.

### 2.5 Delisting returns
Shumway (1997), "The Delisting Bias in CRSP Data", Journal of Finance 52(1), 327-340: omitted delisting returns for negative-reason delists are large, and ignoring them biases returns. https://ideas.repec.org/a/bla/jfinan/v52y1997i1p327-40.html [secondary abstract; full text not read]. Shumway and Warther (1999, JF 54(6)) estimate -55% for missing performance-related Nasdaq delistings https://ideas.repec.org/a/bla/jfinan/v54y1999i6p2361-2379.html [secondary]. The NYSE/AMEX figure (about -30%) I recall from the literature is **[unverified]** here. This matters for Lazy Prices specifically because the paper reports changers predict bankruptcy, so the short leg is exactly where missing delisting returns would bias the result. Survivor-only price data biases both legs in a direction that is hard to sign, so report results with and without a delisting adjustment.

### 2.6 Factor data
- Fama-French library (CRSP-derived): monthly and daily 3-factor, 5-factor (2x3), Momentum, ST and LT Reversal, CSV and TXT. https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html [fetched]. Terms: "We do not allow redistribution of the data in any form, including in software that is distributed"; permission may be rescinded. So download in a script, never commit the files. Historical values can change when CRSP revises (the page says so; since Jan 2025 releases use CRSP's CIZ format).
- Liquidity: Pastor-Stambaugh file `liq_data_1962_2025.txt` "updated through December 2025" on Pastor's Booth data page. https://faculty.chicagobooth.edu/lubos-pastor/data [fetched]; also mirrored at https://faculty.wharton.upenn.edu/wp-content/uploads/2016/11/liq_data_1962_2025.txt [search result, not fetched]. The page states no terms and does not describe columns; read the file header before choosing the traded factor column.
- Risk-free rate is in the Fama-French files. So the paper's "5-factor" spec (market, size, value, momentum, liquidity) is fully reproducible for free through 2025.

## 3. What a quant interviewer will probe

1. **Survivorship in membership and prices**: see 2.3 and 2.4. Membership is reconstructed, early years suspect, delisted prices unverified. Say so up front.
2. **Look-ahead from timing**: use `acceptanceDateTime`, not `filingDate` (2.1). Enter the month after, as the paper does. Pre-2002 timestamps are date-only. Quintile cutoffs must use only past data (the paper is itself ambiguous: prior month vs prior year).
3. **Predecessor alignment**: the paper uses year-ago same-quarter for 10-Qs. Using the previous quarter would introduce seasonality into the Change Score.
4. **Delisting returns**: 2.5. Missing exit returns bias the short leg.
5. **Small sample if S&P 500 only**: about 500 names x about 4 filings per year, over about 20 years, versus the paper's whole universe of 327,130 filing-pairs. The paper's effect is 30-60 bps/month on the full universe; the S&P 500 is large caps where mispricing is likely smaller, so expect noisier, smaller, probably insignificant results. Report the confidence interval, not just the point estimate.
6. **Multiple testing and specification search**: four measures x sections x weights. Pre-register one measure and one weighting (suggest Jaccard or cosine on the whole Filing, value-weighted, 3-month hold) before looking at returns. Do not headline a best cell.
7. **Post-publication decay**: Malloy told Harvard Magazine that as investors adapt "you'd expect to see less predictability" [secondary, https://www.harvardmagazine.com/2019/04/stock-market-efficiency-investors]. I found no peer-reviewed measurement of post-2014 performance; the informal student replication found mixed results. An out-of-sample slice after 2014 is itself a result. Free data lets you cover 2015-2025 which the paper did not.
8. **Factor naming and data integrity**: paper "5-factor" is not FF5 (1.). Fama-French data cannot be redistributed. Tiingo data is internal-use only.
9. **Transaction costs and shorting**: the paper reports average shorting fees from its own data (Table III, unit unclear) and no explicit trading cost model. Free data has no borrow cost series.
10. **Parsing**: Item regexes break on real filings; section boundaries are a first-order source of noise. The paper itself iterated regex exceptions many times.

## 4. Recommended free data stack and caveats

| Layer | Choice | Caveat |
|---|---|---|
| Filings, timestamps | SEC submissions API + bulk `submissions.zip`, 10 req/s, declared User-Agent | Acceptance times are real only from about 2002 |
| CIK to ticker | Key on CIK. Current: `company_tickers_exchange.json`. Past: `formerNames` + manual map | No historical ticker table exists; delisted issuers have empty `tickers` |
| Membership | fja05680/sp500 (MIT) cross-checked against Wikipedia changes | Reconstruction; start the backtest at 2001 at the earliest, state confidence below 2007 |
| Prices | Tiingo free (adjusted, `divCash`, `splitFactor`) in monthly batches; yfinance for the prototype only | Internal use only; 500 symbols/month; delisted coverage untested |
| Factors | Fama-French monthly/daily (MKT, SMB, HML, MOM, rf) + Pastor-Stambaugh liquidity | Download at run time, never commit; FF values can be revised |
| Delisting | Apply a documented assumption (e.g. Shumway-style penalty) to delists identified from filings, and show results with and without it | Rule values are from the literature, not verified here; EDGAR Form 25 for identifying delists is my suggestion, unchecked |

Suggested framing for the portfolio: replicate the whole-Filing, 10-K plus 10-Q, year-ago-Predecessor, 3-month-hold design on the S&P 500 from 2001 onward, report with and without a delisting adjustment, regress on MKT/SMB/HML/MOM/LIQ, and describe it as a **partial replication with known survivorship limits**, not a reproduction of the paper's universe.

## 5. Unresolved
- Does any free source (Tiingo, Stooq, Alpha Vantage free tier, Polygon/Massive free) include prices for delisted tickers? Needs a hands-on test with known delisted names (e.g. Lehman, Enron-era tickers).
- Exact min-edit-distance and Simple normalisation formulas (lost in the PDF text extraction; need the print version or SSRN PDF).
- NYSE/AMEX delisting return convention in Shumway (1997) from the full text.
- Whether the EDGAR Filer Manual 5:30 p.m. rule is unchanged for 10-K/10-Q in current Vol. II (PDF was blocked to scripts).
- Whether the Item 1A-based results hold only post-2005 (Table A-1).
- Glossary check of Predecessor vs the paper's year-ago definition (decision for the design issue, not research).
