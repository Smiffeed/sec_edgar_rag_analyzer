## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues (Smiffeed/sec_edgar_rag_analyzer) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Project Wiki (`wiki/`)
- **Before answering architecture or history questions:** read `wiki/index.md` first, then open only the relevant files in `wiki/pages/`.
- **Ingest / Capture:** when finishing a research finding, experiment, or design decision, create or update a concise note in `wiki/pages/`, add/update its one-line summary in `wiki/index.md`, and append `## [YYYY-MM-DD] ingest | <Title>` to `wiki/log.md`.
- **Compound:** if a Q&A reveals something non-obvious, offer to save it to `wiki/pages/`.
- **Keep it small:** flat `wiki/pages/` only; flag contradictions or stale notes when spotted. Keep canonical terms in `GLOSSARY.md` and formal decisions in `docs/adr/` rather than duplicating them.
