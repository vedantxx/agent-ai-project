# Finance Research Agent — AI-Powered Multi-Tool Analyst

An agentic AI system that answers finance analyst questions by orchestrating six domain-specific tools over a real financial database. Powered by Claude (Anthropic API) with a Streamlit chat interface that shows every tool call and result as the agent works.

## What it does

Ask it anything about the 10-company universe (AAPL, MSFT, GOOGL, AMZN, NVDA, JPM, V, JNJ, KO, WMT) and it will intelligently chain tools to answer:

| Query type | Tools used |
|---|---|
| "Which companies have FCF margin > 20% and low debt?" | `screen_companies` |
| "Give me NVIDIA's full financial profile" | `get_company_profile` |
| "Value Microsoft with 12% growth and 9% WACC" | `get_company_profile` → `estimate_fair_value` |
| "Compare Apple, Microsoft, and Google on valuation" | `compare_peers` |
| "What's Coca-Cola's credit risk?" | `assess_credit_health` |
| "Analyze my portfolio: 40% AAPL, 30% MSFT, 30% V" | `get_portfolio_metrics` |
| "Find the best FCF companies, then value the top one" | `screen_companies` → `estimate_fair_value` |

The chat interface shows a real-time reasoning trace — every tool call, its inputs, and the returned data — so you can see exactly how the agent arrives at its answer. This demonstrates agentic transparency, not just a black-box chatbot.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                   Streamlit Chat UI                         │
│   User Query ──► Agent Loop ──► Final Response              │
│                      │                                      │
│              Tool Call Trace (sidebar)                      │
└──────────────────────┬──────────────────────────────────────┘
                       │  Anthropic SDK (tool use)
                       ▼
              ┌─────────────────┐
              │  Claude         │
              │  (claude-       │
              │  sonnet-4-6)    │
              └────────┬────────┘
                       │ selects & sequences tools
          ┌────────────┼──────────────────────┐
          ▼            ▼                      ▼
   screen_companies  estimate_fair_value  assess_credit_health
   get_company_profile  compare_peers    get_portfolio_metrics
          │
          ▼
   financials.db  (SQLite — built by Project 2)
   company_metrics view · income_statement · ratios_snapshot
```

The agent loop:
1. Receives user message + conversation history
2. Calls Claude with all 6 tool definitions
3. Claude decides which tools to call (and in what order)
4. Tool results are fed back to Claude as `tool_result` messages
5. Claude synthesizes a final analyst-quality response
6. Loop repeats until no more tool calls are needed (max 8 rounds)

## How it connects to the other portfolio projects

This project deliberately re-uses the data infrastructure from the other three:

- **Project 2 (DCF Screener)** → `financials.db` and the `company_metrics` SQL view power `screen_companies`, `get_company_profile`, `compare_peers`, and `assess_credit_health`
- **Project 2 (DCF Valuation)** → `estimate_fair_value` implements the same unlevered FCF + Gordon Growth methodology as `AAPL_DCF_Model.xlsx`, parameterized so the agent can run it for any company on demand
- **Project 3 (Credit Risk)** → `assess_credit_health` applies the credit risk framework (leverage tiers, FCF coverage) and risk-tier classification logic from the credit analysis project
- **Project 1 (Portfolio Dashboard)** → `get_portfolio_metrics` covers the portfolio composition layer; for price-based Sharpe/volatility, point to the Portfolio Dashboard project

The agent is the capstone that ties the analytical work from all three projects into a conversational interface.

## Setup

```bash
# 1. Clone / navigate to this folder
cd project4_finance_agent

# 2. Install dependencies
pip install -r requirements.txt

# 3. Add your Anthropic API key
cp .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=your_key_here
# Free tier key from: https://console.anthropic.com

# 4. Make sure financials.db is accessible
# Either: copy it here from Project 2
cp ../project2_dcf_screener/data_pipeline/financials.db .
# Or: the app auto-detects it if the repo folder structure is intact

# 5. Run the app
streamlit run app.py
```

The app opens at `http://localhost:8501`.

## Files

```
project4_finance_agent/
├── app.py            # Streamlit UI + Claude agentic loop
├── tools.py          # 6 tool functions + tool definitions for the SDK
├── requirements.txt
├── .env.example      # API key template
└── README.md
```

## Key technical concepts demonstrated

**Agentic tool use (Anthropic API)** — The agent uses Claude's native tool use feature: tool schemas are passed to the API, Claude returns `tool_use` blocks when it wants to call a function, the app executes the function, and the result is returned as a `tool_result` message. This loop repeats until Claude stops requesting tools and returns a final text response.

**Tool chaining / multi-step reasoning** — Claude sequences tools autonomously when needed. Asking "find the highest-FCF tech company and value it" results in Claude calling `screen_companies` (with sector="Technology"), extracting the top result, then calling `estimate_fair_value` on that ticker — without you specifying those steps.

**Separation of concerns** — `tools.py` contains pure-Python functions with no agent logic; `app.py` contains the agent loop and UI with no domain logic. This makes the tools independently testable (`python tools.py`) and the agent reusable with a different UI.

**Grounding in real data** — All answers are backed by actual sourced financial data (stockanalysis.com, June 2026), not hallucinated numbers. Every tool call is visible in the sidebar trace so the user can verify the agent isn't making up figures.

## Resume bullet points

```
• Built a multi-tool finance research agent using the Anthropic Claude API (tool use /
  agentic loop), enabling natural-language queries over a structured financial database
  covering 10 S&P 500 companies across five sectors

• Designed and implemented 6 domain-specific tool functions — fundamental screener, DCF
  valuation, credit risk assessor, peer comparator, and portfolio analyzer — as modular
  Python functions callable by the Claude agent via structured JSON schemas

• Architected an agentic loop with multi-step tool chaining: the agent autonomously selects
  and sequences tools (e.g., screen → profile → value) to answer complex analyst queries
  without requiring step-by-step user guidance

• Deployed as a Streamlit chat application with a real-time reasoning trace sidebar
  (showing every tool call and result), demonstrating transparency and explainability
  in AI-powered financial analysis
```

---
*Educational / portfolio project. Not investment advice.*
