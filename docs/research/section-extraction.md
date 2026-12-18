# Research: Section extraction from 10-K/10-Q filings and XBRL access

Ticket: [#2](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/2) (map: #1). Researched 2026-12-18.
Terms (Filing, Section, Predecessor, ...) follow `GLOSSARY.md`.

Evidence labels: **[src]** = read from a primary source (URL given). **[ran]** = I ran it myself on 2026-12-18
(edgartools 6.7.0, unstructured 0.27.39, live SEC data). Experiments are small samples, not benchmarks; see "Limits".

## Recommendation (short)

1. **Discovery and Predecessor lookup:** SEC `submissions` JSON (free, no key). Use it to list a company's 10-K/10-Q
   Filings back to 1994 and to pick the previous same-form Filing.
2. **Section splitting:** use **edgartools** (MIT, released weekly) behind our own thin module that (a) normalizes
   Section ids to `(form, item)` such as `10-K/1A`, (b) records Sections that are only a pointer ("incorporated by
   reference to the Annual Report"), and (c) rejects obviously wrong splits. Splitting is deterministic (no LLM calls).
3. **XBRL financials:** SEC `companyfacts` / `companyconcept` JSON, filtered by `accn` to the Filing. Only exists from
   about 2009 on; before that, financial change detection has to run on the text of Item 7/8.
4. **Drop** `unstructured` for Section splitting. **Do not adopt** sec-api (100 free calls total) or EDGAR-CORPUS
   (10-K only, ends 2020) as the pipeline; EDGAR-CORPUS is useful only as a test oracle.
5. **Budget a gold set:** no source gives trustworthy per-Section accuracy numbers, so we need ~30 hand-checked Filings.

## 1. SEC fair-access rules and free APIs

| Topic | Fact | Source |
|---|---|---|
| Rate limit | "Current max request rate: 10 requests/second"; SEC may lower it. | [src] https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data |
| User-Agent | Must declare one, sample format `Sample Company Name AdminContact@<domain>.com`. | same |
| Other | "Use efficient scripts", download only what you need; botnets/automated crawling outside policy are managed; no technical support. | same |
| Bulk | `/Archives/edgar/Feed/` (daily tar.gz), nightly daily indexes, full/quarterly index rebuilt weekly. | same |
| API auth | None; no API key. CORS not supported on data.sec.gov. | [src] https://www.sec.gov/search-filings/edgar-application-programming-interfaces |
| `submissions` | `https://data.sec.gov/submissions/CIK##########.json`: filing history plus metadata (names, tickers, exchanges). "At least one year of filings or the 1,000 most recent, whichever is more"; older ones in linked files. Latency typically under 1 s. | same |
| `companyconcept` | All XBRL facts for one company and one tag. | same |
| `companyfacts` | All concepts for one company in one call. XBRL APIs update typically under 1 min. | same |
| `frames` | One fact per company for a period, e.g. `us-gaap/AccountsPayableCurrent/USD/CY2019Q1I`. Good for cross-company (Universe) screens. | same |
| Bulk ZIPs | `companyfacts.zip` and `submissions.zip`, rebuilt nightly about 3 a.m. ET. | same |

**[ran]** Apple `submissions`: `recent` holds 1,000 filings; a second file `CIK0000320193-submissions-001.json` covers
1994-01-26 to 2015-10-22 (1,291 filings). So older Filings need an extra request per company. Columns include `form`,
`reportDate`, `primaryDocument`, `isXBRL`, `isInlineXBRL`, which tells us the format of each Filing before downloading it.

**[ran]** `companyfacts` for Apple is 3.9 MB (512 us-gaap concepts), Coca-Cola 5.2 MB (724 concepts). Each fact carries
`accn`, `form`, `fy`, `fp`, `filed`, `frame`, so the facts of one Filing can be selected by `accn`
(companyconcept sample for `NetIncomeLoss`).

**XBRL history (format drift for financials):**
- XBRL phase-in: large filers (float over $5B) from periods ending on/after 2009-06-15; other large accelerated 2010-06-15; all
  remaining US-GAAP filers 2011-06-15. [src] via SEC search summary of Release 33-9002
  (https://www.sec.gov/files/rules/final/2009/33-9002.pdf; I did not read the PDF itself).
- Inline XBRL (XBRL embedded in the HTML): large accelerated filers fiscal periods ending on/after 2019-06-15, accelerated
  2020-06-15, all others 2021-06-15; 10-Q filers comply from their first 10-Q after that date. [src] Release 33-10514
  (https://www.sec.gov/files/rules/final/2018/33-10514.pdf, text read).
- **[ran]** earliest fact in Apple's and Coca-Cola's `companyfacts` is a 2006 period end (a comparative reported inside a
  2009 filing). Nothing exists for 2001-2008 filings. The SEC "Financial Statement Data Sets" also start January 2009
  and are quarterly ZIPs, with an SEC disclaimer on accuracy and no stated licence
  [src] https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets.

## 2. Format drift of the Filing documents

- EDGAR accepted HTML from 1999-06-28 alongside ASCII (Release 33-7685)
  [src] https://www.sec.gov/rules-regulations/1999/05/adoption-updated-edgar-filer-manual.
  The SEC said it was "not now requiring" HTML and that both were official formats
  [src] https://www.sec.gov/info/edgar/regoverview.htm (2006). The current Filer Manual still lists ASCII or HTML 3.2
  [src] via https://www.sec.gov/files/edgar/filermanual/efmvol2-c2.pdf (search summary).
  Consequence: any year back to 2001 can be plain text (`.txt`) or HTML. **[ran]** Ford 10-Q 2004 and Coca-Cola 10-K 2001
  were `.txt`; JNJ and Home Depot 2003 10-Ks were `.txt` too; Apple 2002 and Microsoft 2005 were HTML.
- Two layers of "the file": the **primary document** (e.g. `aapl-20240928.htm`) versus **`full-submission.txt`**, the whole
  SGML submission with every exhibit. **[ran]** Apple FY2024: primary doc 1.5 MB, `full-submission.txt` 9.8 MB.
  `sec-edgar-downloader` always saves `full-submission.txt` and adds `primary-document.*` only if `download_details=True`
  [src] https://github.com/jadchaar/sec-edgar-downloader/blob/master/sec_edgar_downloader/_constants.py and `_orchestrator.py`.
- Form variants in the period: 10-K405 (to 2002), 10-KSB, 10-K/A, 10-KT. sec-api lists 10-K405/10KSB/10-KT/A variants
  as supported [src] https://sec-api.io/docs/sec-filings-item-extraction-api. **[ran]** a 10-K/A (JNJ 2003, `y87795e10vkza.txt`)
  returned zero Sections from edgartools, so amendments must be filtered or handled explicitly.
- **Items incorporated by reference.** Many large filers (IBM 2012, Coca-Cola 2001, GE 2003, Walmart 2003) put Items 7 and
  8 in the annual report to shareholders, typically filed as Exhibit 13 (confirmed for IBM 2012, whose filing lists an
  `EX-13` attachment). **[ran]** their Item 7 text is a short pointer, e.g. IBM: "Refer to pages 18 through 67
  of IBM's 2011 Annual Report to Stockholders, which are incorporated herein by reference." The real content is in an
  `EX-13` attachment. For change detection this matters: comparing two pointers shows "no change" while MD&A changed.
- Item list drifts too: Item 1A/1B exist from FY2005 on, Item 1C (cybersecurity) and 9C appear in 2023-24
  (**[ran]** Apple FY2024 10-K has 1C and 9C; Apple 2002 has neither), Item 6 became `[Reserved]` (**[ran]** Apple FY2024,
  21 chars), Item 4 changed meaning to Mine Safety. A Predecessor may therefore lack a Section the new Filing has.
  10-Q has Part I Items 1-4 and Part II Items 1-6, so ids collide across Parts (Part I Item 1 is financial statements, Part II
  Item 1 is legal proceedings): a Section id must include the Part for 10-Q.

## 3. Candidates

### 3.1 edgartools (https://github.com/dgunning/edgartools)

- MIT, 6.7.0 released 2026-12-17, weekly releases (6.3.0 on 2026-11-17 to 6.7.0), ~3.0k stars, Python 3.11+ [src] PyPI
  https://pypi.org/pypi/edgartools/json and GitHub releases API. Changelog shows daily bug fixing; 6.0 and 6.1 renamed or removed
  some 5.x APIs (README "Upgrading to 6.0") so pin the version.
- Respects the 10 req/s limit and needs an identity (`set_identity(...)` or `EDGAR_IDENTITY`) [src] README.
- Section approach, from source: hybrid detector: TOC-based (confidence 0.95) then heading-based (0.7-0.9) then regex pattern
  (0.6), with filing-agent-specific TOC parsing [src]
  https://github.com/dgunning/edgartools/blob/main/edgar/documents/extractors/hybrid_section_detector.py.
- Self-reported quality: the maintainers' own perf note says their section tracker "holds 99 detection defects across
  31,691 documents" and that section code is "slated for rewrite" [src]
  https://github.com/dgunning/edgartools/blob/main/engineering/analysis/perf-baseline/section-extraction-profile.md
  (at most about 0.3 logged defects per 100 documents; defects are found by users, so this is a lower bound on the real rate). Cost: 6-9 s per large 10-K
  (their baseline: 6.6 s sections vs 1.9 s parse for Morgan Stanley).
- XBRL: standardized income statement, balance sheet, cash flow from XBRL; `company.get_financials()`; it uses the same
  SEC JSON APIs and the filing's own XBRL [src] https://github.com/dgunning/edgartools/blob/main/docs/guides/financial-data.md.
- Note: the README also advertises a hosted product (edgar.tools). The library itself is free and needs no key.

**[ran] results (12 hand-picked Filings, 2001-2024):**

| Filing | Result |
|---|---|
| Apple 10-K 2002 (HTML), 2024 (iXBRL) | Clean: 17 and 23 Sections, Item 1/1A/7/7A/8 with plausible sizes (e.g. 2024 Item 1A 68.9k chars, Item 7 15.5k) |
| Microsoft 2005, XOM 2008, JNJ 2015, WMT 2019 (HTML) | 20-23 Sections each, standard Item list |
| Apple 10-Q 2010, Tesla 10-Q 2023 | 10 and 12 Sections: Part I Items 1-4 and Part II Items 1, 1A, 2, 3, 5, 6 (Apple) / 1-6 (Tesla) |
| Coca-Cola 10-K 2001 (`.txt`), GE 2003, JNJ 2003 (`.txt`) | Works but ids are inconsistent: some Sections keyed `business`, `mda`, `financial_statements`, others `part_ii_item_5`. Items 7/8 are pointer stubs (legitimately, Exhibit 13) |
| IBM 2012 | Item 1 returned under key `business` (42.8k chars) rather than `part_i_item_1`; a spurious key `cybersecurity` (a sub-heading) and `exhibit_index` that is really Schedule II |
| Ford 10-Q 2004 (`.txt`) | 7 Sections; Part I Item 3 and Part II Items 3-4 absent from output (not verified against source) |
| Intel 10-K 2020 | **Wrong**: 11 Sections, keys mapped to wrong items (`part_i_item_2` = 90.8k chars of "Manufacturing Capital", `part_i_item_3` = a Note 20). Intel appears to use a non-standard cross-reference layout (inferred; sec-api also names Intel as hard to parse) |
| Walmart 10-K 2003 | Only 7 Sections; Items 1 and 2 not found |

Crude probe over 10 large caps (10-K 2003/2010/2020, 10-Q 2003/2010/2020, first Filing returned for the year): required Item
headings found in 2/9, 4/10, 6/10 10-Ks and 6/9, 10/10, 8/10 10-Qs. **This number understates quality** (Microsoft 2020 is fine
but its headings omit the words "Item N"; Apple's Item 8 starts with "Index to ..."; one hit was a 10-K/A; legitimate pointers count
as found). Treat it as "expect a double-digit percent of filings to need review", not as an accuracy rate.

### 3.2 sec-edgar-downloader + own parser (https://github.com/jadchaar/sec-edgar-downloader)

- MIT, 5.1.0 (2026-02-02), pushed 2026-06-22, ~730 stars [src] PyPI + GitHub API. It only downloads; there is no Section logic.
- Throttles to 10 req/s with `pyrate_limiter`, builds the User-Agent from `Downloader(company, email)`, default start date
  1994-01-01, uses `submissions` JSON [src] `_sec_gateway.py` and `_constants.py` in the repo.
- Good fit for fetching the primary document and `full-submission.txt`, so what we keep today. We would write the Section
  splitter ourselves: realistic only as a regex splitter on `Item N.` headings with TOC de-duplication, which is the same
  problem edgartools already solves with 4,800+ commits of fixes. Not recommended unless we want zero dependencies.

### 3.3 unstructured (https://github.com/Unstructured-IO/unstructured)

- Apache-2.0, 0.27.39 (2026-12-02), very active, but README lists no SEC-specific features and `partition_html` returns a flat list
  of elements [src] README, PyPI.
- **[ran] current `parse.py`** (copied `clean_text` + `partition_html`, no changes):

  | Input | Elements | Elements starting "Item N" | Hierarchy |
  |---|---|---|---|
  | Apple FY2024 primary doc | 711 | 23 (all typed `Text`, not `Title`) | none |
  | Apple FY2024 `full-submission.txt` | 1,366 (includes exhibits) | 23 | none |
  | Apple FY2002 primary doc | 1,014 | 26 | none |

  The Item headings are present as ordinary elements, but nothing assigns the elements between two headings to an Item, so there
  is no Section object, no Part/Item metadata and no TOC handling (the TOC rows and body headings both appear). 8-13 s per file.
  `ingest.py` also keeps only `limit=1` filing and the `except Downloader.ValueError` clause references an attribute that does
  not exist on the class (it would raise `AttributeError` if reached). Both would have to change for on-demand history.
- Verdict: usable as a text/table cleaner, but it is not a Section splitter. Adding Section logic on top = re-implementing
  edgartools.

### 3.4 edgar-crawler (https://github.com/lefterisloukas/edgar-crawler)

- GPL-3.0, last push 2025-07-18, 556 stars, 9 open issues [src] GitHub API. 10-K, 10-Q and 8-K to JSON; 10-Q keys like
  `part_1_item_2`; README admits item extraction "may fail" on some older 10-Qs, falling back to full-part text.
- It is the tool that built EDGAR-CORPUS with "regular expressions" after removing tables and stripping HTML [src]
  https://arxiv.org/pdf/2109.14394 (I read the PDF text). GPL-3.0 is a problem if we copy code into the repo; running it as a
  separate tool is fine. Slower maintenance than edgartools. Reasonable runner-up and a second opinion for cross-checking.

### 3.5 sec-api.io Extractor (https://sec-api.io/docs/sec-filings-item-extraction-api)

- Commercial. Free key = **100 API calls total** (not per month); Personal $49/mo, Business $199/mo; Personal and Business
  are internal use only [src] https://sec-api.io/pricing. One item per call, so a 10-K with 8 Sections costs 8 calls.
  At 100 calls the free tier covers about 12 Filings. Not viable for "any filer, any year".
- Its own docs are the most candid accuracy statement I found: about 1 in 1,000 filings with merged sections are not covered;
  "pre-2002 filings may lack standard structure"; Citigroup, GE and Intel are called hard to parse; "for backtesting, focus on
  post-2004 filings". This matches what I saw with edgartools (GE 2003, Intel 2020 problematic). No accuracy rate is published.

### 3.6 EDGAR-CORPUS (https://huggingface.co/datasets/eloukas/edgar-corpus)

- 10-K annual reports only, 1993-2020 (paper table: 38,009 filings, 6.5B tokens), 20 `section_*` fields, Apache-2.0,
  ~40 GB, "needs further cleaning"; no accuracy figures given [src] dataset card + paper. Tables removed, so numeric tables
  are lost. No 10-Q, nothing after 2020, so it cannot serve the "monitor new Filings" use case.
  Useful as a free regression oracle for old 10-Ks (compare our Section boundaries to theirs on a sample), not as storage.

## 4. How current `parse.py` compares

| Need | `parse.py` today | edgartools |
|---|---|---|
| Section per Item (1A, 7, ...) | No (flat elements) | Yes, dict keyed by Part/Item |
| 10-Q | not distinguished | Part I/II Items |
| `.txt` and HTML | only runs `partition_html` on `full-submission.txt`, so exhibits and XBRL blobs are parsed too | picks the primary document, handles `.txt` |
| Predecessor comparison | impossible without Section ids | possible once ids are normalized |
| Speed | 8-13 s | 1-9 s |
| Cost | none | none (no LLM) |

## 5. Trade-offs

- **edgartools:** fastest route and active maintenance, MIT. Risks: fast-moving API (pin version, wrap it), inconsistent
  Section keys across eras (we must normalize), a real failure tail on non-standard layouts (Intel, Walmart 2003) and
  amendments. It is a large dependency (needs Python 3.11+; repo is 3.12, fine).
- **Own parser:** full control and no dependency, but months of edge cases; only worth it later for the failure tail.
- **Pointers to Exhibit 13:** we must either fetch `EX-13` text when Item 7/8 is a stub (extra requests, still within
  10 req/s) or flag the Section as "not comparable". Decision needed before Change Scores are trusted for older or large filers.
- **XBRL JSON:** exact and free but only 2009+; restated values mean we should pin facts to the Filing's `accn`, not take the
  latest value.
- **Rate limit:** 10 req/s is generous for on-demand use, but backfilling a Universe (say 500 companies x 20 years x 4 Filings)
  is about 40k documents, over an hour at 10 req/s if nothing else is slow; use bulk `submissions.zip` for discovery.

## 6. Limits of this research

- Experiments are small: 12 hand-picked Filings plus a crude 58-run probe. No gold labels; no claim of accuracy percentage.
- edgartools failure counts come from its own tracker (self-reported).
- The Filer Manual and 33-9002 phase-in dates were taken from search summaries of the SEC pages; 33-10514 was read directly.
- Scripts were run in a temp directory outside the repo; no application code changed.

## Open questions

1. How do we treat a Section that is only an incorporation-by-reference pointer: follow to EX-13, or mark not comparable?
2. Required accuracy for splits? Needs a hand-labelled gold set (about 30 Filings across 2001-2025, incl. Intel, GE, Walmart-style layouts).
3. Do we score amendments (10-K/A) and variants (10-K405, 10-KSB, 10-KT) or exclude them?
4. Is financial change detection acceptable text-only before 2009?
5. Normalized Section id scheme across eras (Item 4 meaning change, 1C/9C new), and what a missing Section in the Predecessor means.
