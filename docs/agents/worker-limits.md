# Limits for workers and reviewers

For an agent that got its task from a coordinator. The task may add limits; only the owner can lift one of these.

**Money and outside services**
- Test the LLM step with a fake transport and an invented key. A real call, and the first paid run, are the owner's.
- Work from stored Filings or fixtures. `www.sec.gov`, `data.sec.gov` and `openrouter.ai` are off limits.
- Send no name or email of the owner (the git user included) to any service.

**Secrets**
- Use `.env.example` with invented values. Leave every `.env` file unread.
- The repository is public: code, commits, PRs and wiki hold no personal details, local paths or secrets.

**The owner's data and containers**
- Port 5433, `data/filings` and the Compose project `sec_edgar_rag_analyzer` (containers, volumes, network, images) are the owner's. Copy stored Filings to your own folder before you use them.
- Start your own database under your own project name and port: `ENV_FILE_PATH=.env.example SEC_DB_PORT=<free port> docker compose -p <task> up -d sec-db`.
- Finish with `docker compose -p <task> down -v`, always with `-p`, and remove the image tags you made. Never run `docker system prune`.

**The machine**
- The owner works on it at the same time: at most 6 processes.
- Scratch files go in your scratchpad, outside the worktree. dbt output of a review goes there too (`--target-path`, `--log-path`).
