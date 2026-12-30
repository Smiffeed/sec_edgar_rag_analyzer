# Alert annotation

Issue [#14](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/14), `src/engine/alert_annotation.py`. Terms: `GLOSSARY.md`; where it runs: `docs/adr/0002-postgres-dbt-storage.md` (dbt applies the alert gate before it).

- `annotate_alerts(changes, client)` is pure: no network, no storage, no gate check. `changes` are `SectionChangeInput(accession_number, section_id, passages)` that already passed the gate; `client(prompt)` returns `LlmResponse(text, model_id, cost_usd)`. One call per Section Change, in input order, none for an empty input. A Section Change with no passages raises `ValueError` before any call.
- It returns `AnnotationResult(alerts, rejections)`. A `ChangeAlert` has accession number, Section id, summary, 1 to 3 categories, model id and cost. A `Rejection` has the same identity, a reason, model id and cost, so the budget (#15) can count money spent on unusable replies. No retry; an exception from the client propagates.
- The prompt carries only the added, removed and modified passages (both versions of a modified one), each text as one quoted JSON string so a line break in the filing cannot forge a label, between `<<<FILING TEXT START>>>` and `<<<FILING TEXT END>>>`. `<<<` and `>>>` inside passages are spaced out so filing text cannot close the block.
- Validation: reject a reply that is not a string or not JSON (a Markdown fence is stripped first; deep nesting counts as not JSON), a summary with a NUL or lone surrogate (Postgres cannot store it), an empty summary, no category, or more than 3 categories (counted before mapping). A category outside `CATEGORIES` (case-insensitive match) becomes `Other`; repeats are merged.
- Not here: OpenRouter client (#16), budget cap, cache, input cap and truncation flag (#15).
