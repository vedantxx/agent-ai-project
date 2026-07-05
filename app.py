"""
app.py — Finance Research Agent
=================================
Multi-tool finance analyst agent with a Streamlit chat interface.
Supports two FREE providers — no API costs:

  PROVIDER=groq   → Groq cloud (free tier, fast, great quality)
                    Sign up at console.groq.com, grab a free API key.
  PROVIDER=ollama → Ollama local (fully offline, no account needed)
                    Install from ollama.ai, then: ollama pull qwen2.5:14b

Configure in .env (copy .env.example → .env and fill in).

Run:
    streamlit run app.py
"""

import json
import os

import openai
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from tools import TOOL_DEFINITIONS_OAI, TOOL_FUNCTIONS

# ── Provider config ───────────────────────────────────────────────────────────

PROVIDER = os.getenv("PROVIDER", "groq").lower()

if PROVIDER == "ollama":
    CLIENT = openai.OpenAI(
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        api_key="ollama",  # Ollama doesn't check the key — any string works
    )
    MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
else:  # groq (default)
    CLIENT = openai.OpenAI(
        base_url="https://api.groq.com/openai/v1",
        api_key=os.getenv("GROQ_API_KEY", ""),
    )
    MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

# ── Page config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Finance Research Agent",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .tool-call-box {
        background-color: #1e2130;
        border-left: 3px solid #4a9eff;
        border-radius: 4px;
        padding: 8px 12px;
        margin: 4px 0;
        font-family: monospace;
        font-size: 0.82em;
        color: #a0b4d0;
    }
    .tool-result-box {
        background-color: #141824;
        border-left: 3px solid #22c55e;
        border-radius: 4px;
        padding: 8px 12px;
        margin: 4px 0;
        font-family: monospace;
        font-size: 0.78em;
        color: #88a898;
        max-height: 200px;
        overflow-y: auto;
    }
    .step-header {
        font-size: 0.75em;
        font-weight: 600;
        color: #6b7280;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        margin-top: 8px;
    }
</style>
""", unsafe_allow_html=True)

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are a senior finance analyst assistant with expertise in equity research, \
fundamental analysis, DCF valuation, credit risk, and portfolio construction.

You have access to a 10-company financial database covering: Apple (AAPL), Microsoft (MSFT), \
Alphabet (GOOGL), Amazon (AMZN), NVIDIA (NVDA), JPMorgan Chase (JPM), Visa (V), \
Johnson & Johnson (JNJ), Coca-Cola (KO), and Walmart (WMT).

Your tools:
- screen_companies: Filter companies by FCF margin, leverage, ROE, sector
- get_company_profile: Full financials for one company
- estimate_fair_value: 5-year DCF → implied share price + BUY/HOLD/SELL
- compare_peers: Side-by-side comparison across companies
- assess_credit_health: Credit risk tier + leverage analysis
- get_portfolio_metrics: Weighted fundamentals for a custom portfolio

ALWAYS call a tool to get real data before answering analytical questions — never guess at numbers. \
After tool results, give a clear, structured analyst-quality response citing specific figures."""

# ── Agent loop ────────────────────────────────────────────────────────────────

def run_agent(user_message: str, history: list[dict], steps_container) -> tuple[str, list]:
    """Run the agentic tool-use loop. Returns (final_text, steps_list)."""

    if PROVIDER == "groq" and not os.getenv("GROQ_API_KEY"):
        return ("⚠️ GROQ_API_KEY not set. Add it to your .env file and restart.", [])

    # Build message history
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for turn in history:
        messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": user_message})

    steps = []
    final_response = ""

    for round_num in range(1, 9):  # max 8 rounds
        response = CLIENT.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOL_DEFINITIONS_OAI,
            tool_choice="auto",
            max_tokens=4096,
            temperature=0.1,
        )

        msg = response.choices[0].message
        finish = response.choices[0].finish_reason

        # Capture any text in this response
        if msg.content:
            final_response = msg.content

        # No more tool calls → done
        if finish == "stop" or not msg.tool_calls:
            break

        # Append assistant message (with tool_calls) to history
        messages.append(msg)

        # Execute each tool call
        for tc in msg.tool_calls:
            fn_name = tc.function.name
            fn_args = json.loads(tc.function.arguments)

            steps.append({"type": "call", "name": fn_name, "input": fn_args})

            fn = TOOL_FUNCTIONS.get(fn_name)
            if fn is None:
                result = {"error": f"Unknown tool: {fn_name}"}
            else:
                try:
                    result = fn(**fn_args)
                except Exception as e:
                    result = {"error": str(e)}

            steps.append({"type": "result", "name": fn_name, "result": result})

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, default=str),
            })

    # Render trace in sidebar
    with steps_container:
        if steps:
            st.markdown("**Agent reasoning trace**")
            for s in steps:
                if s["type"] == "call":
                    st.markdown(f'<div class="step-header">🔧 {s["name"]}</div>', unsafe_allow_html=True)
                    st.markdown(
                        f'<div class="tool-call-box">{json.dumps(s["input"], indent=2)}</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(f'<div class="step-header">✅ result</div>', unsafe_allow_html=True)
                    snippet = json.dumps(s["result"], indent=2, default=str)
                    if len(snippet) > 800:
                        snippet = snippet[:800] + "\n  …"
                    st.markdown(
                        f'<div class="tool-result-box">{snippet}</div>',
                        unsafe_allow_html=True,
                    )

    return final_response, steps

# ── Session state ─────────────────────────────────────────────────────────────

if "messages" not in st.session_state:
    st.session_state.messages = []

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    provider_label = f"{'🟣 Groq' if PROVIDER == 'groq' else '🟢 Ollama'} · {MODEL}"
    st.caption(provider_label)
    st.title("Finance Research Agent")
    st.caption("Multi-tool AI analyst · 10-company universe")

    st.divider()
    st.subheader("💬 Try asking:")
    examples = [
        "Which companies pass FCF margin > 20% AND Debt/EBITDA < 1.5x?",
        "Give me NVIDIA's full financial profile",
        "Value Microsoft with 12% revenue growth and 9% WACC",
        "Compare Apple, Microsoft, and Alphabet",
        "What's the credit risk on Coca-Cola?",
        "Analyze a portfolio: 40% AAPL, 30% MSFT, 20% V, 10% JNJ",
        "Find the best FCF tech company and then value it",
    ]
    for p in examples:
        if st.button(p, use_container_width=True, key=p[:32]):
            st.session_state["pending"] = p

    st.divider()
    st.subheader("⚙️ Agent Trace")
    steps_panel = st.container()

    st.divider()
    if st.button("Clear conversation", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# ── Main chat ─────────────────────────────────────────────────────────────────

st.title("📈 Finance Research Agent")
st.caption("AAPL · MSFT · GOOGL · AMZN · NVDA · JPM · V · JNJ · KO · WMT")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

prompt = st.session_state.pop("pending", None) or st.chat_input("Ask a finance question…")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Agent working…"):
            response_text, _ = run_agent(
                user_message=prompt,
                history=st.session_state.messages[:-1],
                steps_container=steps_panel,
            )
        st.markdown(response_text)

    st.session_state.messages.append({"role": "assistant", "content": response_text})
