# Restructure Plan — Finance Research Agent + Portfolio Repo

Status: PROPOSED (no code changes yet)
Scope: (A) refactor `finance-research-agent` to production-grade structure, (B) create an `LLMs-in-Finance`-style portfolio repo. Tooling: pytest, GitHub Actions, Docker.

---

## Guiding decision: two repos, not one monorepo

The reference repo (hananedupouy/LLMs-in-Finance) is a **notebook collection**. Your webapp is an **application**. A 10+ yr engineer keeps those separate:

1. **`finance-research-agent`** (already a git repo) — standalone flagship app with CI, tests, Docker. This is the repo recruiters clone and run.
2. **`llms-in-finance`** (new repo) — portfolio/showcase: notebooks, paper summaries, experiments, with a README that links to the flagship app. Mirrors the reference repo's shape (Agents / RAG / Multimodal / Papers) and maps to your Phase 2–5 roadmap.

Nesting an existing git repo inside another forces submodules — friction with no benefit. Cross-linking READMEs achieves the "one portfolio" effect.

---

## Part A — Refactor `finance-research-agent`

### Target structure (src layout)

```
finance-research-agent/
├── pyproject.toml              # deps + ruff + pytest config (replaces requirements.txt)
├── README.md
├── CLAUDE.md
├── LICENSE                     # MIT
├── Makefile                    # make install / lint / test / run / docker
├── Dockerfile
├── docker-compose.yml          # app + optional ollama service
├── .env.example
├── .gitignore
├── .github/workflows/ci.yml
├── src/finance_agent/
│   ├── __init__.py
│   ├── config.py               # Settings class — all env reads live here
│   ├── llm.py                  # provider factory: groq | ollama → OpenAI client
│   ├── agent/
│   │   ├── loop.py             # run_agent() — pure, no Streamlit imports
│   │   └── prompts.py          # SYSTEM_PROMPT
│   ├── tools/
│   │   ├── __init__.py         # registry: TOOL_FUNCTIONS, TOOL_DEFINITIONS(+OAI)
│   │   ├── screening.py        # screen_companies
│   │   ├── profile.py          # get_company_profile, compare_peers
│   │   ├── valuation.py        # estimate_fair_value (DCF math split into pure fn)
│   │   ├── credit.py           # assess_credit_health
│   │   └── portfolio.py        # get_portfolio_metrics
│   └── db.py                   # connection factory, injectable db path
├── app/
│   ├── streamlit_app.py        # UI only — chat, sidebar, trace rendering
│   └── styles.css
├── data/
│   └── financials.db           # moved here; see repo-hygiene below
├── scripts/
│   └── smoke_test.py           # the current `python tools.py` check
├── tests/
│   ├── conftest.py             # tmp SQLite fixture seeded with 2–3 fake companies
│   ├── test_screening.py
│   ├── test_profile.py
│   ├── test_valuation.py       # golden-number DCF tests (hand-computed expected values)
│   ├── test_credit.py
│   ├── test_portfolio.py
│   └── test_agent_loop.py      # fake LLM client returning scripted tool_calls
├── evals/                      # placeholder for Phase 5
└── docs/
    ├── architecture.md         # diagram from README, expanded
    └── adr/
        ├── 0001-hand-rolled-agent-loop.md
        ├── 0002-sqlite-over-postgres.md
        └── 0003-groq-free-tier.md
```

### Key refactors (why, not just where)

1. **Decouple agent loop from UI.** `run_agent()` currently takes a Streamlit container and renders the trace itself. Change it to accept an optional `on_step` callback and return `(text, steps)`. Streamlit renders; tests assert. This is the single highest-value change — it makes the loop testable and lets Phase 4 reuse it headless (or behind FastAPI later).
2. **Config object.** `config.py` with a `Settings` dataclass (or pydantic-settings): provider, model, api key, db path, max rounds. Kills the scattered `os.getenv` calls; one place to mock in tests.
3. **DB path injection.** `db.py` exposes `get_connection(db_path: Path = settings.db_path)`. Removes the hard-coded `project2_dcf_screener` fallback and enables the test fixture. Each tool takes `conn` or uses the factory — no module-level globals.
4. **Split `tools.py` (660 lines) by domain.** One file per tool area; each file keeps function + its schema dict adjacent (or use a small `@tool(schema=...)` decorator that auto-registers). Registry assembled in `tools/__init__.py`; the OAI-format conversion stays as the existing comprehension.
5. **Extract pure DCF math.** `valuation.py`: `project_dcf(base_revenue, assumptions) -> DCFResult` with no DB access, called by the tool wrapper. Golden tests become trivial, and it removes the AAPL-only `net_cash` special case (make `net_cash` a column/lookup with 0 default instead of an `if ticker == "AAPL"` branch).
6. **Typed results.** Tools keep returning dicts (that's what the LLM consumes) but internally build them from small dataclasses where it clarifies (DCFResult, CreditAssessment).

### Testing strategy

- `conftest.py` builds an in-memory SQLite db with the same schema (`company_metrics` view, `income_statement`, `ratios_snapshot`) seeded with fake tickers — tests never touch the real `financials.db`.
- DCF: 2–3 hand-computed golden cases + edge cases (WACC ≤ terminal growth, zero shares).
- Agent loop: fake OpenAI-compatible client that returns scripted responses (tool_call round → stop round). Asserts tool dispatch, error capture, max-round cutoff. No network, no mock library needed beyond a stub class.
- Target: ~25–35 tests, sub-second suite.

### CI (`.github/workflows/ci.yml`)

- Triggers: push + PR to main.
- Jobs: `lint` (ruff check + format --check) → `test` (pytest, Python 3.11 & 3.12 matrix) → `docker` (build image, no push).
- Add badge row to README (CI status, Python versions, license).

### Docker

- `Dockerfile`: `python:3.12-slim`, install from `pyproject.toml`, copy `src/ app/ data/`, non-root user, `HEALTHCHECK` on Streamlit's `/_stcore/health`, entrypoint `streamlit run app/streamlit_app.py`.
- `docker-compose.yml`: `app` service + optional `ollama` service (profile-gated) so the fully-offline mode is one command: `docker compose --profile ollama up`.

### Repo hygiene (do first — cheap, high signal)

- `git rm --cached project_management.docx` — internal PM artifact, doesn't belong in a public portfolio repo. Keep locally or move to the portfolio repo's private notes.
- `.claude/settings.local.json` — untrack; keep `.claude/launch.json` only if intentional.
- `financials.db` (48 KB): acceptable to keep tracked at this size, but move to `data/` and note in README it's a build artifact of the data pipeline. If it grows, replace with `scripts/build_database.py` + gitignore.
- Add `LICENSE` (MIT), `data/`-aware `.gitignore` entries (`.chroma/`, `*.db-journal`).
- `.env` already ignored ✅ — but the key inside it was created before `.gitignore`; it was never committed (verified), no rotation needed.

### Migration sequence (each = one PR-sized commit, matching your convention)

1. `chore: repo hygiene — untrack PM docs and local settings, add LICENSE`
2. `refactor: adopt src/ layout with pyproject.toml (no behavior change)` — move code, fix imports, keep app running.
3. `refactor: split tools.py into domain modules with central registry`
4. `refactor: decouple agent loop from Streamlit via on_step callback`
5. `feat: config module + injectable db path`
6. `test: unit tests for all 6 tools + agent loop (fixture-seeded SQLite)`
7. `ci: GitHub Actions — ruff, pytest matrix, docker build`
8. `feat: Dockerfile + compose with optional ollama profile`
9. `docs: architecture.md + ADRs 0001–0003, README badges`

Rule for steps 2–5: after every commit, `streamlit run` still works and `scripts/smoke_test.py` passes. No big-bang rewrite.

---

## Part B — `llms-in-finance` portfolio repo (new)

```
llms-in-finance/
├── README.md                   # showcase: sections, links, screenshots/GIFs
├── LICENSE
├── projects.md                 # index table: project → repo link → stack → status
├── agents/                     # Phase 4 experiments (notebooks + writeups)
│   └── README.md
├── rag/                        # Phase 2 experiments
│   └── README.md
├── multimodal/                 # Phase 3 experiments
│   └── README.md
├── evals/                      # Phase 5 benchmark writeups + results
│   └── README.md
└── papers/                     # paper summaries (the reference repo's best feature)
    └── README.md
```

- Root README mirrors the reference repo's structure: hero description, "What's inside" section per area, and a prominent card linking to **finance-research-agent** with a screenshot of the chat UI + trace sidebar.
- Each phase of your roadmap produces two artifacts: production code in the app repo, and an exploratory notebook + short writeup here. That's exactly the pattern that made the reference repo popular.
- Start it thin (READMEs + Phase 1 writeup only). An empty-folder skeleton looks worse than a small real one.

---

## What I'd explicitly NOT do

- No LangChain — preserves your hand-rolled-loop interview story (per CLAUDE.md).
- No FastAPI/Postgres/K8s yet — over-engineering a 10-company demo reads as poor judgment, not seniority. ADRs saying "SQLite because X, would swap at Y scale" read as seniority.
- No pre-commit hooks for now (you deferred ruff/pre-commit) — CI enforces lint instead.
- No monorepo merge of the two repos.

## Open questions before implementation

1. Repo name: keep `finance-research-agent` or rename (e.g. `finance-agent`)?
2. Should `venv/` be replaced with `uv` for dependency management? (Fast, modern; pairs well with pyproject.toml. Low risk.)
3. Portfolio repo: create on GitHub now with Phase 1 writeup, or wait until Phase 2 ships?
