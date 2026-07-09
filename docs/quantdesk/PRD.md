# PRD: QuantDesk — Personal AI Quant Fund (MVP)

**Author**: Ved (vaj8717@nyu.edu)
**Status**: Draft
**Last updated**: 2026-07-09
**Engineering lead**: Ved + Claude Code
**Source**: Grill-session scope, `thinking/2026-07-08-quant-fund-copilot-scoping.md` (vault)

> **Simulation disclaimer (global, non-negotiable)**: QuantDesk is an educational paper-trading simulation. No real money, no brokerage connectivity, no financial advice. Every user-facing surface carries this disclaimer.

---

## 1. Problem Statement

**What problem are we solving?**
Retail investors have no way to experience how a systematic quant fund operates — signal generation, portfolio construction, and continuous rebalancing are opaque institutional processes. Existing robo-advisors hide the machinery; trading apps push manual stock-picking, which evidence shows most retail investors do badly.

**Who has this problem?**
Primary (product framing): retail investors curious about systematic investing.
Primary (real audience): FDE/AI-engineer interviewers evaluating Ved's ability to ship an agentic AI system with real quantitative depth.

**How do we know?**
- Robo-advisors (Betterment, Wealthfront) prove demand for delegated investing but expose zero reasoning
- Portfolio-project landscape: chatbots dominate; a live multi-agent system with measurable trading logic is differentiated
- Grill-session decision: user stock-picking removed because it makes AI decorative rather than load-bearing

**If we don't solve it**: the project reads as another LLM wrapper; no measurable alpha story; weak interview artifact.

---

## 2. Goals and Success Metrics

**Primary metric**: End-to-end live demo completes without intervention — onboarding → system-generated portfolio → 5-minute rebalance loop visibly rotating holdings → portfolio-vs-SPY chart updating. Pass/fail, demoable any market day.

**Secondary metrics**:
- Rebalance loop latency: signal computation + rotation decision < 60s per cycle for 3 portfolios
- Backtest harness reproduces any rotation decision from stored signals (audit trail 100% of trades)
- Portfolio-vs-SPY tracking renders ≥ 5 trading days of divergence history

**Counter-metrics (don't hurt)**:
- Simulation honesty: no claim of real-time execution; data delay (~15 min, yfinance) labeled on chart
- Momentum rotation is never labeled "arbitrage" anywhere in UI or docs

**Non-goals (MVP)**:
- NOT real-money trading or brokerage integration
- NOT the full 8-agent institutional catalog (MVO, Black-Litterman, Fama-French, VaR suite) — roadmap phase 2+
- NOT commodities/F&O execution (questionnaire captures interest; MVP trades equities + index ETFs only)
- NOT millisecond HFT — 5-minute cadence is an explicit demo proxy, stated as such
- NOT mobile app

---

## 3. Solution Overview

A Next.js web app where a user signs in with Google, completes a 4-question investment-policy questionnaire, and receives up to 3 system-generated paper portfolios (max 10 stocks each) selected from a curated ~50–100 name liquid universe.

**Two-speed architecture (grill decision Q6=A):**
- **Slow layer — Fundamental Agent (LLM)**: runs weekly + on new-filing/major-news triggers. Pulls SEC filings, 10-Ks, news; produces a fundamental score (0–100: profitability, leverage, growth, sentiment components) per universe name. Score gates *universe eligibility* — the trading layer only holds names above threshold. Score-drop events surface in the rotation log ("MSFT below fundamental threshold — flagged for exit review").
- **Fast layer — trading loop (deterministic + ML)**: every 5 minutes during market hours, an agentic orchestrator fetches 5-min bars, computes TA features (momentum, RSI, MACD, volume deltas), calls an **ML classifier** (logistic regression / gradient boosting — NOT an LLM) that outputs P(up) for the next 5-min bar (15-min fallback when 5-min signal is weak), combines prediction + momentum rules + fundamental eligibility, and executes rotations directly (grill Q3=C: agent has execution authority; paper money makes this safe). Expected classifier accuracy 51–55% — reported honestly with walk-forward validation; the near-chance result is itself the interview story (market efficiency at short timescales).
- **Protective rules (deterministic layer only, never LLM-gated)**: per-position stop-loss % (tighter for Low-risk policies) checked every cycle; portfolio-level circuit breaker (day loss > X% → all-cash + user notification). Wording discipline: stop-loss *limits* downside; it cannot prevent loss (gap risk documented).

**Fundamental Q&A (grill Q5=A)**: user asks questions about held/candidate companies; agent answers via grounded RAG over the fetched filings/news — every answer cites its source chunk, agent refuses when the docs don't contain the answer, faithfulness measured with RAGAS and published. Advice-bait questions ("should I buy X?") deflect to simulation framing + cited facts. The claim is "grounded, citation-backed, faithfulness-evaluated" — never "no hallucinations."

Dashboard shows holdings with budget-weight %, fundamental score per holding, a portfolio-vs-SPY line chart, and a rotation log where every trade carries its signal rationale (prediction, rules fired, fundamental status, protective events).

UI direction: Lovable/Replit-grade polish, shadcn/ui + Tailwind. Frontend shell generated via Lovable/Replit prompt (see repo `docs/`), agent backend wired in Claude Code.

---

## 4. User Stories

**As a** new user,
**I want to** answer a short questionnaire about risk, markets, domains, and budget,
**so that** the system builds portfolios matching my constraints without me picking stocks.

Acceptance criteria:
- [ ] 4 steps: risk appetite (Low/Medium/High), market interests (multi-select), domain interests (multi-select), budget (min $1,000–max $100,000 paper)
- [ ] Low risk → generated portfolio is index-ETF weighted, labeled "index-fund style (simulated)"
- [ ] Answers persist as Investment Policy, visible + editable in profile
- [ ] Policy change triggers regeneration offer, never silent rebuild

**As a** user,
**I want** the system to generate a 10-stock portfolio with weights from my budget,
**so that** I see systematic selection instead of my own guesses.

Acceptance criteria:
- [ ] Generation completes < 2 min; progress shown per agent stage
- [ ] Exactly ≤ 10 names; weights sum to 100% of budget; each weight shown as % and $
- [ ] Every pick carries a one-line signal rationale (e.g. "top-decile 20-day momentum in Tech universe")
- [ ] User approves or rejects whole portfolio; reject requires reason (stored); max 3 active portfolios enforced with disabled-state tooltip

**As a** user watching the dashboard,
**I want to** see holdings, weights, and portfolio-vs-SPY performance,
**so that** I can judge whether the system beats passive indexing.

Acceptance criteria:
- [ ] Holdings table: ticker, weight %, $ allocation, entry price, current P&L
- [ ] Line chart: portfolio value vs SPY, same starting budget, 5-min granularity, data-delay label
- [ ] Rotation log: timestamp, sold X → bought Y, triggering signal, before/after weights

**As a** user,
**I want** the system to rotate weak holdings automatically every 5 minutes,
**so that** I see the algorithm operate live.

Acceptance criteria:
- [ ] Loop runs every 5 min during US market hours; idle badge off-hours
- [ ] Underperformance rule and momentum-replacement rule are deterministic and documented
- [ ] Rotation respects policy (domain filter, risk band) and 10-stock cap
- [ ] Every rotation reproducible from stored signal snapshot (audit trail)

---

### User-story grill decisions (grill session 3, 2026-07-09)

- **Rejection flow (Q1=B)**: reject requires structured reason (too concentrated / wrong sector mix / too volatile / other free-text). Regeneration explicitly honors the reason and shows what changed; max 3 regenerations per slot per day (LLM cost + forces policy edit over infinite rerolls). Accumulated rejection reasons persist as portfolio-level constraints, visible in UI, and double as eval data.
- **Policy versioning (Q2=A)**: Investment Policy edits create immutable versions; each portfolio pins the version it was generated under (`policy_version_id`) and its loop trades under that pin. UI badge when pinned ≠ current; migration = per-portfolio regeneration offer. Never forced rebuild, never hybrid old/new behavior.
- **Notifications (Q3)**: MVP = in-app only (bell, red banner on affected portfolio card, morning-briefing modal on next login). Email (Resend/SES) = Phase D flag alongside deployment. Rationale: protective actions are autonomous — notification is informational; consequence of late awareness on paper money = zero.
- **Market-closed first run (Q4=B, revised 2026-07-09)**: portfolio generation works any time using last-close data, badged "built from [Fri] close — paper trading resumes [Mon] 9:30 ET." Dashboard pre-fills 60-day historical chart (no empty screens); rotation loop shows idle state + countdown to open. Every screen demoable 24/7 without fabricating data; only live trading waits for the market.

## 5. Detailed Requirements

### 5.1 Universe
- Static curated list, ~50–100 liquid US large-caps + index/sector ETFs, tagged by sector/domain
- Stored as versioned file in repo; survivorship-bias limitation documented

### 5.2 Signal engine (MVP quant layer)
- 5-min OHLCV bars via yfinance (60-day history cap accepted)
- Indicators: momentum (multi-window returns), RSI, MACD, volume confirmation
- Composite momentum score per name; entry = score threshold + trend confirmation; exit = score decay or stop-loss %
- All parameters in one config file — tunable, documented

### 5.3 Rotation rule
- Holding flagged when momentum score falls below universe median for N consecutive cycles
- Replacement = highest-scoring universe name passing policy filter not already held
- Cooldown per name to prevent thrash; max rotations/day cap

### 5.4 Paper execution
- Fill at next available bar price + slippage haircut (config)
- Cash never negative; fractional shares allowed

### 5.5 Auth + persistence
- Google OAuth (NextAuth); Postgres: users, policies, portfolios, holdings, signals, rotations

---

## 6. Edge Cases

| Scenario | Expected behavior |
|----------|------------------|
| Market closed | Loop idles, badge shows next-open countdown; chart frozen with label |
| yfinance rate-limit/outage | Skip cycle, log, retry next cycle; no partial rotation |
| Budget too small for 10 names | Reduce count, floor $50/position, note on portfolio |
| All universe names below entry threshold | Hold cash remainder, dashboard shows "no qualifying signals" |
| Two portfolios select same stock | Allowed — portfolios independent |
| User deletes portfolio mid-cycle | Loop skips deleted; audit log retained |
| Duplicate rotation targets in same cycle | Deterministic ranking tiebreak (score, then liquidity) |

---

## 7. Technical Considerations — System Design (grill session 2, 2026-07-09)

**Process topology: web + worker.** Two processes: (1) Next.js app — UI + auth only; (2) Python worker — data fetch, signals, ML classifier, LLM agents, rotations. They never call each other; both read/write the same Postgres (shared source of truth). Worker builds first as CLI (Phase A), UI reads its tables later.

**Stateless cycles.** Worker RAM holds nothing between cycles. Each 5-min cycle: read full state from Postgres → pure computation → write → exit. Crash/restart-safe (laptop sleep tolerated), every cycle reproducible from stored inputs, trigger mechanism trivial (`while True: cycle(); sleep(300)` or APScheduler — nothing precious lives in the process).

**One atomic transaction per cycle.** All writes of a cycle (rotations, cash, weights, logs, state) commit as a single Postgres transaction. Crash before commit = DB untouched, cycle reruns next tick. Half-applied rotations (sold X, never bought Y) impossible by construction.

**Data model: event log + now-tables.** Append-only, never-edited event tables = truth: `signals`, `rotations`, `protective_events`, `portfolio_snapshots`. Mutable `holdings` = derived read cache. Current state rebuildable by replaying events. UI mapping (Ved's call): Dashboard shows the "now" table; separate **History tab** in sidebar surfaces the event log.

**UI freshness: polling for MVP.** Browser re-fetches every 30–60s — data heartbeat is 5 min, realtime transport unjustified. SSE upgrade = Phase D demo polish, feature-flagged.

**LLM failure: graceful degradation with staleness budget.** Trading loop uses last-known fundamental scores; every score carries its timestamp, shown in UI ("scored 6d ago"). Past 14 days staleness a name drops to ineligible individually. LLM outage = logged event + scheduled retry, never a fund halt.

**Tech stack (grill session 4, 2026-07-09):**
- **Database: Postgres via Docker Compose from day one** (image `pgvector/pgvector:pg17`) — matches Phase D deploy target (Neon), no mid-project migration, native concurrent web+worker access
- **Vector store: pgvector extension, same database** — filing chunks + embeddings (`sentence-transformers`, local, free) as regular tables; SQL joins between chunks and holdings ("chunks WHERE ticker held") that standalone vector DBs can't do
- **Schema ownership: Python/Alembic owns ALL migrations** ("schema ownership follows write ownership" — worker writes 90% of tables); Next.js uses Drizzle introspection mode, generates TS types, never migrates. NextAuth tables folded into Alembic once.
- **LLM: Groq free tier (llama-3.3-70b) for build**, provider behind env var (project 1 pattern) — swap to Claude API for demo polish if fundamental scores read shallow. Known gotcha: 12K TPM, pace the weekly scoring batch.
- **Backtest: custom loop (~200 lines), backtest/live parity** — the same `decide(bars, state) -> orders` function runs in backtest and live worker, only the data feed differs. Walk-forward via scikit-learn `TimeSeriesSplit`. vectorbt/backtrader rejected: logic duplication = parity drift.

**Carried from v1:**
- LangGraph orchestration for agent stages (Data → Research → Portfolio → Execution → Report), each stage's output persisted
- Feature flag: rotation loop "recommend-only" mode (approval queue) — phase 2 human-gate option
- Disclaimers as shared layout component, cannot be omitted per-page

---

## 8. Launch Plan

1. Phase A — data + signal engine + backtest harness (CLI, no UI): prove signals on 60-day history
2. Phase B — portfolio generation + paper execution + Postgres persistence
3. Phase C — Next.js UI (Lovable shell → wired), auth, dashboard
4. Phase D — live 5-min loop + rotation log + README with measured results

**Go/no-go per phase**: previous phase's proof command passes (each phase ships a runnable verification script).

**Rollback**: loop feature-flagged off → static portfolios still viewable.

---

## 9. Open Questions

- [x] Filings source DECIDED (2026-07-09): SEC EDGAR official API (data.sec.gov) — free, no key, 10 req/s, User-Agent header required. News via yfinance headlines. agent-reach dependency dropped.
- [ ] Data upgrade path if yfinance 5-min proves too flaky (Alpha Vantage free tier? Polygon $29/mo?)
- [ ] ML classifier features/window sizes — settle during Phase A with walk-forward validation

**Settled via grill session 2026-07-09**: system picks stocks (Q1=B); agentic orchestrator with execution authority (Q3=C); ML classifier predicts, not LLM (Q4=B); grounded-RAG claim wording (Q5=A); two-speed fundamental/technical split (Q6=A); stop-loss + circuit breaker in deterministic layer; local-first, deploy at Phase D (Q7=C).

---

## 10. Timeline (aggressive, AI-assisted)

| Phase | Estimate |
|-------|----------|
| A — signal engine + backtest | 2-3 sessions |
| B — portfolio gen + execution | 2 sessions |
| C — UI + auth | 3-4 sessions |
| D — live loop + polish | 2 sessions |
