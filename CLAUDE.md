# Finance AI Agent — Project Brief for Claude Code

## What this is
A production-grade financial AI system built to demonstrate AI engineering skills
for Forward Deployment Engineer and AI Engineer roles. Each phase adds a new
capability on top of the last. The goal is a live, documented, GitHub-hosted
codebase that showcases the full modern AI stack in a finance domain.

## Career context
Builder: Ved (NYU, vaj8717@nyu.edu)
Background: Finance + Project Management
Target roles: AI Engineer, Forward Deployment Engineer (Anthropic, Scale AI, Cohere, etc.)
PM background is a deliberate advantage — FDE roles require scoping, communication,
and fast prototyping alongside technical depth.

---

## Current state — Phase 1 COMPLETE ✅

### What's built
- `app.py` — Streamlit chat UI + agentic tool-use loop (Groq via OpenAI SDK)
- `tools.py` — 6 domain-specific finance tools:
  - `screen_companies` — SQL screener (FCF margin, Debt/EBITDA, ROE filters)
  - `get_company_profile` — full TTM financials + 5yr income history
  - `estimate_fair_value` — 5-year unlevered DCF → implied share price + signal
  - `compare_peers` — side-by-side valuation and quality metrics
  - `assess_credit_health` — leverage tiers + FCF coverage analysis
  - `get_portfolio_metrics` — weighted fundamentals for custom portfolios
- `financials.db` — SQLite database, 10 companies (AAPL MSFT GOOGL AMZN NVDA JPM V JNJ KO WMT),
  5-year income statements, ratios snapshot, company_metrics view

### Tech stack (Phase 1)
- LLM: Groq free tier, `llama-3.3-70b-versatile`
- SDK: `openai` Python package (OpenAI-compatible endpoint)
- UI: Streamlit
- Data: SQLite via Python `sqlite3`
- Provider config: `.env` with PROVIDER=groq, GROQ_API_KEY

### How to run
```bash
source venv/bin/activate
streamlit run app.py
```
Verify tools work: `python tools.py` (should print ✓ OK six times)

---

## Roadmap

### Phase 2 — RAG + Embeddings + Vector DB (NEXT)
**Goal:** Agent can answer questions about earnings calls, 10-K filings, and financial news
using semantic search — not just the SQL database.

**What to build:**
- Ingest earnings call transcripts + 10-K excerpts for the 10 companies
- Chunk and embed documents using `sentence-transformers` (free, local)
- Store embeddings in ChromaDB (free, local, no account)
- Add a `search_documents` tool to `tools.py` — takes a query, returns top-k relevant chunks
- Add a RAG Agent specialist that uses this tool
- Update `app.py` to route document questions to RAG agent

**Tech:**
- Embeddings: `sentence-transformers` (`all-MiniLM-L6-v2` model, runs locally)
- Vector DB: `chromadb` (local persistence in `.chroma/` folder)
- Documents: earnings call transcripts from SEC EDGAR or scraped from stockanalysis.com

**Key files to add:**
- `ingest.py` — chunking + embedding pipeline
- `tools.py` — add `search_documents` tool
- `data/transcripts/` — raw earnings call text files

**Interview talking point:** "I chose ChromaDB for local development — same API as Pinecone,
zero cost, no data leaving the machine. In production I'd swap to Pinecone or Weaviate
with one config change."

---

### Phase 3 — Multimodal (PDF + Image analysis)
**Goal:** User can upload a PDF (annual report, 10-K, analyst note) or a chart image
and the agent reasons about it.

**What to build:**
- PDF parsing with `pdfplumber` — extract text and tables from uploaded PDFs
- Image analysis — pass chart screenshots to Groq's vision model
  (`llama-3.2-11b-vision-preview` or `llava-v1.5-7b-4096-preview`)
- Streamlit file uploader in `app.py`
- Add `analyze_document` and `analyze_chart_image` tools

**Tech:**
- PDF: `pdfplumber` (extracts text + tables cleanly)
- Vision: Groq vision endpoint (free tier, same API key)
- Streamlit: `st.file_uploader`

---

### Phase 4 — Multi-Agent System + Knowledge Graph
**Goal:** True multi-agent architecture with an Orchestrator routing to specialist agents.
Knowledge graph adds relationship reasoning (supply chains, competitors, sector linkages).

**Agents to build:**
- `OrchestratorAgent` — classifies query, routes to right specialist
- `FundamentalAgent` — existing SQL tools (Phase 1)
- `RAGAgent` — earnings calls + filings (Phase 2)
- `MultimodalAgent` — PDFs + charts (Phase 3)
- `GraphAgent` — entity relationships

**Knowledge Graph:**
- Library: `networkx` (pure Python, no install friction)
- Entities: Company, Sector, Executive, Competitor, Supplier, Customer
- Relationships: COMPETES_WITH, SUPPLIES_TO, OPERATES_IN, LED_BY
- Visualization: `pyvis` (interactive HTML graph)
- Example query: "If TSMC has supply chain issues, which companies in our universe are exposed?"

**Tech:**
- Agent orchestration: manual loop (NOT LangChain — shows you understand the primitives)
- Graph: `networkx` + `pyvis`

---

### Phase 5 — Evals
**Goal:** Systematic measurement of agent quality. This is what separates a demo from
a production system, and what FDE interviewers specifically look for.

**What to build:**
- RAG evals with RAGAS: context relevance, faithfulness, answer relevance scores
- Tool selection evals: does the agent pick the right tool for each query type?
- DCF accuracy eval: does `estimate_fair_value` match the Excel model output?
- A benchmark script that runs 20 test queries and scores each one
- `docs/evals/results.md` — published scores with commentary

**Tech:**
- `ragas` library for RAG pipeline evaluation
- Custom eval harness in `evals/run_evals.py`

---

## File structure (target end state)
```
finance-ai-agent/
├── CLAUDE.md                  ← this file
├── README.md                  ← flagship GitHub document
├── app.py                     ← Streamlit UI + agent loop
├── tools.py                   ← all tool functions + definitions
├── ingest.py                  ← Phase 2: embedding pipeline
├── agents/
│   ├── orchestrator.py        ← Phase 4
│   ├── fundamental.py
│   ├── rag_agent.py
│   ├── multimodal.py
│   └── graph_agent.py
├── graph/
│   ├── build_graph.py         ← Phase 4: knowledge graph
│   └── entities.py
├── evals/
│   ├── run_evals.py           ← Phase 5
│   └── test_queries.json
├── data/
│   ├── transcripts/           ← earnings call text files
│   └── filings/               ← 10-K excerpts
├── docs/
│   ├── architecture.md
│   └── evals/results.md
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## Key decisions to preserve
- **No LangChain** — agent loop is hand-rolled. Shows understanding of primitives.
  LangChain is a valid choice but hand-rolled is more impressive in interviews.
- **ChromaDB local first** — swap to Pinecone/Weaviate with one config change
- **Groq free tier** — `llama-3.3-70b-versatile` for text, `llama-3.2-11b-vision-preview` for images
- **Streamlit UI** — fast to build, looks professional, easy to demo live
- **SQLite not Postgres** — appropriate for a 10-company dataset; note this in docs

## Commit convention
```
feat: Phase 2 — RAG pipeline with ChromaDB and earnings call ingestion
fix: handle missing EBITDA for bank tickers in screener tool
docs: add architecture decision record for vector DB choice
eval: RAG pipeline scores 0.82 context relevance on 20-query benchmark
```

## When helping with this project
- Always check what phase we're on before suggesting new code
- Preserve existing tool function signatures — `app.py` depends on them
- Run `python tools.py` after any change to tools.py to verify all 6 tools still pass
- Keep `.env` keys out of any committed files
- Each new phase gets a commit with a descriptive message following the convention above
