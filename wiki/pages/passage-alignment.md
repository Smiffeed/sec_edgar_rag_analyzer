# Passage alignment

Issue [#12](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/12), `src/engine/passage_alignment.py`. Terms: `GLOSSARY.md`; where it runs: `docs/adr/0002-postgres-dbt-storage.md` (dbt decides which Section Changes reach it).

- `align_passages(current_text, predecessor_text, embedder, *, alignment_threshold=ALIGNMENT_THRESHOLD)` is pure: no gate, no status, no I/O. It returns `PassageAlignment(passages, word_count)`; each `Passage` has `kind` (added, removed, modified), `current_text` (None for removed), `predecessor_text` (None for added) and `word_count` (words of the current text, 0 for removed). Issue #23 stores these fields.
- `ALIGNMENT_THRESHOLD = 0.8` is a placeholder until the evaluation tunes it.
- Steps: split both texts into sentences; sentences equal after whitespace and case normalisation are unchanged, repeats counted; the embedder is called once with all unmatched sentences (never when either side has none); pairing is one-to-one, highest cosine first, ties by sentence order, stopping below the threshold. Output order: added and modified in current order, then removed in Predecessor order, original wording kept.
- Sentence splitting is a stdlib regex: a blank line always ends a sentence, a single line break does not; decimals and abbreviations ("Inc.", "U.S.", "No. 5") do not split. Curly quotes may close or open a sentence, a bullet (•) or a numbered item such as "(1)" starts one, and "approx.", "Sec." and "Reg." do not split. Known limit: a sentence ending in an abbreviation or a single letter ("Class B. Each share"), or one starting lowercase, is not split.
- Cost: 500 unmatched sentences per side with 1024-number vectors took about 2.5 s (pure Python, `math.sumprod`).
