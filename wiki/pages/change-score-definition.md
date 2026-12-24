# Change Score definition

Decided 2026-12-24 in the wayfinder ticket [Change Score definition and change taxonomy](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/5) (full resolution in its last comment).

- Formal decision: `docs/adr/0001-change-score-definition.md` (year-ago Predecessor, TF-cosine per Section, text only).
- Terms: `GLOSSARY.md` (Predecessor, Change Score, Not comparable).
- Non-obvious points: Item 8 is not scored; EX-13 pointer Sections are Not comparable in v1; the LLM only summarises and categorises alerts (9 closed categories, max 3) under a $5 hard stop; the backtest needs a Section-to-Filing roll-up (open in Backtest design).
