"""
tools.py — Finance Agent Tool Functions
========================================
Six domain-specific tools the Claude agent can call. Each returns a dict
that Claude receives as a tool_result, reads, and incorporates into its
response. All tools query the SQLite database built in Project 2
(project2_dcf_screener/data_pipeline/financials.db) — no external API
calls required at tool runtime.

Run this file directly to smoke-test all tools:
    python tools.py
"""

import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Optional

# ── Database path ─────────────────────────────────────────────────────────────
# Looks for financials.db first next to this file, then in Project 2's folder.
_HERE = Path(__file__).parent
_DB_CANDIDATES = [
    _HERE / "financials.db",
    _HERE.parent / "project2_dcf_screener" / "data_pipeline" / "financials.db",
]

def _get_db_path() -> str:
    for p in _DB_CANDIDATES:
        if p.exists():
            return str(p)
    raise FileNotFoundError(
        "financials.db not found. Copy it from "
        "project2_dcf_screener/data_pipeline/financials.db into this folder, "
        "or run project2_dcf_screener/data_pipeline/build_database.py first."
    )

def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(_get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


# ── Tool 1: Screen companies ──────────────────────────────────────────────────

def screen_companies(
    min_fcf_margin: float = 0.0,
    max_debt_ebitda: float = 99.0,
    sector: Optional[str] = None,
    min_roe: float = 0.0,
) -> dict:
    """
    Screen companies using fundamental quality filters.

    Args:
        min_fcf_margin: Minimum FCF margin % (e.g. 15 = 15%). Default 0.
        max_debt_ebitda: Maximum Debt/EBITDA multiple (e.g. 2). Default no limit.
        sector: Filter to a specific sector (e.g. "Technology"). Default all sectors.
        min_roe: Minimum ROE % (e.g. 20 = 20%). Default 0.

    Returns:
        Dict with list of passing companies and their key metrics.
    """
    with _conn() as conn:
        cur = conn.cursor()
        query = """
            SELECT ticker, name, sector,
                   ROUND(ttm_fcf_margin, 2)   AS fcf_margin_pct,
                   debt_ebitda,
                   ROUND(roe, 2)              AS roe_pct,
                   ROUND(roa, 2)              AS roa_pct,
                   pe_ratio,
                   ev_ebitda,
                   ROUND(revenue_cagr_4yr_pct, 2) AS revenue_cagr_pct
            FROM company_metrics
            WHERE ttm_fcf_margin >= ?
              AND (debt_ebitda IS NULL OR debt_ebitda <= ?)
              AND roe >= ?
        """
        params: list = [min_fcf_margin, max_debt_ebitda, min_roe]
        if sector:
            query += " AND LOWER(sector) = LOWER(?)"
            params.append(sector)
        query += " ORDER BY fcf_margin_pct DESC"

        rows = cur.execute(query, params).fetchall()
        companies = [dict(r) for r in rows]

    return {
        "screen_criteria": {
            "min_fcf_margin_pct": min_fcf_margin,
            "max_debt_ebitda": max_debt_ebitda,
            "min_roe_pct": min_roe,
            "sector_filter": sector,
        },
        "companies_passing": len(companies),
        "results": companies,
    }


# ── Tool 2: Get company profile ───────────────────────────────────────────────

def get_company_profile(ticker: str) -> dict:
    """
    Retrieve the full fundamental profile for a single company.

    Args:
        ticker: Stock ticker symbol (e.g. "AAPL", "MSFT").

    Returns:
        Dict with TTM financials, valuation ratios, and 5-year income statement.
    """
    ticker = ticker.upper().strip()
    with _conn() as conn:
        cur = conn.cursor()

        # Current snapshot from company_metrics view
        snap = cur.execute(
            "SELECT * FROM company_metrics WHERE ticker = ?", (ticker,)
        ).fetchone()
        if not snap:
            return {"error": f"Ticker '{ticker}' not found in the database. "
                             f"Available: AAPL, MSFT, GOOGL, AMZN, NVDA, JPM, V, JNJ, KO, WMT"}

        # 5-year income statement history
        history = cur.execute(
            """SELECT fiscal_label, revenue, revenue_growth, gross_profit,
                      operating_income, net_income, eps_diluted, ebitda,
                      fcf, fcf_margin, operating_margin, profit_margin
               FROM income_statement
               WHERE ticker = ?
               ORDER BY period_order""",
            (ticker,),
        ).fetchall()

        income_history = [dict(r) for r in history]

    return {
        "ticker": ticker,
        "name": snap["name"],
        "sector": snap["sector"],
        "ttm_metrics": {
            "revenue_mm": snap["ttm_revenue"],
            "net_income_mm": snap["ttm_net_income"],
            "ebitda_mm": snap["ttm_ebitda"],
            "ebitda_margin_pct": snap["ttm_ebitda_margin"],
            "fcf_mm": snap["ttm_fcf"],
            "fcf_margin_pct": snap["ttm_fcf_margin"],
            "profit_margin_pct": snap["ttm_profit_margin"],
            "revenue_cagr_4yr_pct": snap["revenue_cagr_4yr_pct"],
        },
        "valuation": {
            "price": snap["price"],
            "market_cap_mm": snap["market_cap"],
            "pe_ratio": snap["pe_ratio"],
            "ev_ebitda": snap["ev_ebitda"],
        },
        "returns": {
            "roe_pct": snap["roe"],
            "roa_pct": snap["roa"],
            "debt_ebitda": snap["debt_ebitda"],
            "debt_equity": snap["debt_equity"],
        },
        "income_history": income_history,
    }


# ── Tool 3: Estimate fair value (simplified DCF) ─────────────────────────────

def estimate_fair_value(
    ticker: str,
    revenue_growth_pct: float = 7.0,
    ebit_margin_pct: float = 25.0,
    wacc_pct: float = 10.0,
    terminal_growth_pct: float = 2.5,
    tax_rate_pct: float = 21.0,
    da_pct_of_revenue: float = 3.0,
    capex_pct_of_revenue: float = 3.0,
) -> dict:
    """
    Run a simplified 5-year unlevered DCF to estimate fair value per share.

    Args:
        ticker: Stock ticker (e.g. "AAPL").
        revenue_growth_pct: Annual revenue growth rate % for all 5 years (e.g. 8 = 8%).
        ebit_margin_pct: EBIT margin % (e.g. 25 = 25%).
        wacc_pct: Discount rate % (e.g. 10 = 10%).
        terminal_growth_pct: Gordon Growth terminal rate % (must be < WACC).
        tax_rate_pct: Effective tax rate %.
        da_pct_of_revenue: D&A as % of revenue.
        capex_pct_of_revenue: Capex as % of revenue.

    Returns:
        Dict with projected FCFs, enterprise value, equity value, implied share price.
    """
    ticker = ticker.upper().strip()
    with _conn() as conn:
        cur = conn.cursor()
        snap = cur.execute(
            """SELECT cm.ttm_revenue, r.price, r.market_cap,
                      r.debt_ebitda, cm.ttm_ebitda, cm.ttm_fcf, cm.name
               FROM company_metrics cm
               JOIN ratios_snapshot r ON r.ticker = cm.ticker
               WHERE cm.ticker = ?""",
            (ticker,),
        ).fetchone()
        if not snap:
            return {"error": f"Ticker '{ticker}' not found."}

        # Get net cash from aapl_balance_sheet if available, else estimate
        if ticker == "AAPL":
            bs = cur.execute(
                "SELECT net_cash FROM aapl_balance_sheet WHERE period_order = 0"
            ).fetchone()
            net_cash = bs["net_cash"] if bs else 0
        else:
            net_cash = 0  # Conservative: treat unknown net cash as 0

        # Approximate diluted shares = market_cap / price
        price = snap["price"] or 1
        market_cap = snap["market_cap"] or 0
        shares_mm = market_cap / price if price else 0
        total_debt_approx = (snap["ttm_ebitda"] or 0) * (snap["debt_ebitda"] or 0)

    wacc = wacc_pct / 100
    g = terminal_growth_pct / 100
    tax = tax_rate_pct / 100
    rev_g = revenue_growth_pct / 100
    ebit_m = ebit_margin_pct / 100
    da_pct = da_pct_of_revenue / 100
    capex_pct = capex_pct_of_revenue / 100

    if wacc <= g:
        return {"error": "WACC must be greater than terminal growth rate."}

    base_revenue = snap["ttm_revenue"] or 0
    fcfs, pv_fcfs = [], []
    revenue = base_revenue

    for yr in range(1, 6):
        revenue *= (1 + rev_g)
        ebit = revenue * ebit_m
        nopat = ebit * (1 - tax)
        da = revenue * da_pct
        capex = revenue * capex_pct
        fcf = nopat + da - capex
        pv = fcf / ((1 + wacc) ** yr)
        fcfs.append(round(fcf, 1))
        pv_fcfs.append(round(pv, 1))

    sum_pv = sum(pv_fcfs)
    terminal_value = fcfs[-1] * (1 + g) / (wacc - g)
    pv_tv = terminal_value / ((1 + wacc) ** 5)
    enterprise_value = sum_pv + pv_tv
    equity_value = enterprise_value + net_cash
    implied_price = equity_value / shares_mm if shares_mm else 0
    upside = (implied_price - price) / price if price else 0

    return {
        "ticker": ticker,
        "name": snap["name"],
        "assumptions": {
            "revenue_growth_pct": revenue_growth_pct,
            "ebit_margin_pct": ebit_margin_pct,
            "wacc_pct": wacc_pct,
            "terminal_growth_pct": terminal_growth_pct,
            "tax_rate_pct": tax_rate_pct,
        },
        "projections": {
            "projected_fcfs_mm": fcfs,
            "pv_of_fcfs_mm": pv_fcfs,
            "sum_pv_fcf_mm": round(sum_pv, 1),
            "terminal_value_mm": round(terminal_value, 1),
            "pv_of_terminal_value_mm": round(pv_tv, 1),
        },
        "valuation": {
            "enterprise_value_mm": round(enterprise_value, 1),
            "net_cash_mm": net_cash,
            "equity_value_mm": round(equity_value, 1),
            "shares_outstanding_mm": round(shares_mm, 1),
            "implied_share_price": round(implied_price, 2),
            "current_price": price,
            "upside_downside_pct": round(upside * 100, 1),
            "signal": "BUY" if upside >= 0.15 else ("SELL" if upside <= -0.15 else "HOLD"),
        },
        "note": "Simplified DCF — constant revenue growth and margin across 5 years. "
                "For a full model with year-by-year assumptions, see AAPL_DCF_Model.xlsx.",
    }


# ── Tool 4: Compare peers ─────────────────────────────────────────────────────

def compare_peers(tickers: list[str]) -> dict:
    """
    Side-by-side comparison of multiple companies on key valuation and quality metrics.

    Args:
        tickers: List of ticker symbols (e.g. ["AAPL", "MSFT", "GOOGL"]).

    Returns:
        Dict with a formatted peer comparison table.
    """
    tickers = [t.upper().strip() for t in tickers]
    with _conn() as conn:
        cur = conn.cursor()
        placeholders = ",".join("?" * len(tickers))
        rows = cur.execute(
            f"""SELECT ticker, name, sector,
                       ROUND(ttm_fcf_margin, 2)        AS fcf_margin_pct,
                       ROUND(ttm_ebitda_margin, 2)     AS ebitda_margin_pct,
                       pe_ratio,
                       ev_ebitda,
                       debt_ebitda,
                       ROUND(roe, 2)                   AS roe_pct,
                       ROUND(roa, 2)                   AS roa_pct,
                       ROUND(revenue_cagr_4yr_pct, 2)  AS revenue_cagr_pct,
                       price,
                       market_cap
                FROM company_metrics
                WHERE ticker IN ({placeholders})
                ORDER BY roe_pct DESC""",
            tickers,
        ).fetchall()

    found = {r["ticker"] for r in rows}
    missing = [t for t in tickers if t not in found]

    return {
        "tickers_requested": tickers,
        "tickers_found": list(found),
        "tickers_not_found": missing,
        "comparison": [dict(r) for r in rows],
        "metric_definitions": {
            "fcf_margin_pct": "Free Cash Flow / Revenue (TTM) — higher is better",
            "ebitda_margin_pct": "EBITDA / Revenue (TTM)",
            "pe_ratio": "Price / Trailing EPS — lower = cheaper",
            "ev_ebitda": "Enterprise Value / EBITDA — lower = cheaper",
            "debt_ebitda": "Total Debt / EBITDA — lower = stronger balance sheet",
            "roe_pct": "Return on Equity — higher = more profitable relative to equity base",
            "revenue_cagr_pct": "4-year revenue CAGR",
        },
    }


# ── Tool 5: Assess credit health ──────────────────────────────────────────────

def assess_credit_health(ticker: str) -> dict:
    """
    Assess the credit quality and financial risk of a company.

    Args:
        ticker: Stock ticker symbol.

    Returns:
        Dict with credit metrics, risk tier, and plain-language assessment.
    """
    ticker = ticker.upper().strip()
    with _conn() as conn:
        cur = conn.cursor()
        snap = cur.execute(
            """SELECT cm.ticker, cm.name, cm.sector,
                      cm.ttm_ebitda, cm.ttm_fcf, cm.ttm_revenue,
                      r.debt_ebitda, r.debt_equity, r.market_cap
               FROM company_metrics cm
               JOIN ratios_snapshot r ON r.ticker = cm.ticker
               WHERE cm.ticker = ?""",
            (ticker,),
        ).fetchone()
        if not snap:
            return {"error": f"Ticker '{ticker}' not found."}

    debt_ebitda = snap["debt_ebitda"]
    fcf = snap["ttm_fcf"] or 0
    ebitda = snap["ttm_ebitda"] or 1
    total_debt_est = debt_ebitda * ebitda if debt_ebitda else None
    fcf_to_debt = (fcf / total_debt_est) if (total_debt_est and total_debt_est > 0) else None

    # Risk tier logic
    if debt_ebitda is None:
        tier = "UNCLASSIFIED"
        rationale = "Insufficient data (bank/insurance structure — Debt/EBITDA not applicable)."
    elif debt_ebitda < 1.0:
        tier = "LOW RISK"
        rationale = "Debt/EBITDA < 1x — very low leverage; company could repay debt in under a year from operating earnings alone."
    elif debt_ebitda < 2.0:
        tier = "INVESTMENT GRADE"
        rationale = "Debt/EBITDA 1–2x — conservative leverage, consistent with investment-grade credit quality."
    elif debt_ebitda < 3.5:
        tier = "MODERATE RISK"
        rationale = "Debt/EBITDA 2–3.5x — manageable but warrants monitoring; typical for leveraged buyout targets."
    elif debt_ebitda < 5.0:
        tier = "ELEVATED RISK"
        rationale = "Debt/EBITDA 3.5–5x — high leverage; may struggle to service debt in a downturn."
    else:
        tier = "DISTRESSED"
        rationale = "Debt/EBITDA > 5x — distressed territory; likely speculative-grade (high-yield) credit."

    # FCF coverage adds context
    if fcf_to_debt is not None:
        if fcf_to_debt > 0.5:
            fcf_comment = "Strong FCF-to-debt coverage (>50%) — can de-lever quickly from free cash flow."
        elif fcf_to_debt > 0.2:
            fcf_comment = "Adequate FCF-to-debt coverage (20–50%)."
        elif fcf_to_debt > 0:
            fcf_comment = "Weak FCF-to-debt coverage (<20%) — limited ability to de-lever organically."
        else:
            fcf_comment = "Negative FCF — company is burning cash; cannot de-lever from operations."
    else:
        fcf_comment = "FCF coverage not calculable."

    return {
        "ticker": ticker,
        "name": snap["name"],
        "sector": snap["sector"],
        "credit_metrics": {
            "debt_ebitda": debt_ebitda,
            "debt_equity": snap["debt_equity"],
            "ttm_fcf_mm": fcf,
            "total_debt_est_mm": round(total_debt_est, 1) if total_debt_est else None,
            "fcf_to_debt_pct": round(fcf_to_debt * 100, 1) if fcf_to_debt is not None else None,
        },
        "risk_tier": tier,
        "rationale": rationale,
        "fcf_coverage_comment": fcf_comment,
    }


# ── Tool 6: Portfolio metrics ─────────────────────────────────────────────────

def get_portfolio_metrics(tickers: list[str], weights: list[float]) -> dict:
    """
    Compute weighted-average fundamental metrics for a portfolio of stocks.

    Args:
        tickers: List of ticker symbols (e.g. ["AAPL", "MSFT", "GOOGL"]).
        weights: Portfolio weights as percentages that sum to 100
                 (e.g. [50, 30, 20] means 50% AAPL, 30% MSFT, 20% GOOGL).

    Returns:
        Dict with weighted portfolio P/E, FCF yield, ROE, leverage, and
        diversification breakdown.
    """
    tickers = [t.upper().strip() for t in tickers]
    if len(tickers) != len(weights):
        return {"error": "Number of tickers must match number of weights."}
    total_w = sum(weights)
    if abs(total_w - 100) > 0.5:
        return {"error": f"Weights must sum to 100 (got {total_w:.1f})."}

    w_fracs = [w / 100 for w in weights]

    with _conn() as conn:
        cur = conn.cursor()
        placeholders = ",".join("?" * len(tickers))
        rows = cur.execute(
            f"""SELECT ticker, name, sector, pe_ratio, ev_ebitda,
                       ROUND(ttm_fcf_margin, 2) AS fcf_margin_pct,
                       ROUND(roe, 2) AS roe_pct,
                       debt_ebitda, market_cap
                FROM company_metrics
                WHERE ticker IN ({placeholders})""",
            tickers,
        ).fetchall()

    data = {r["ticker"]: dict(r) for r in rows}
    missing = [t for t in tickers if t not in data]
    if missing:
        return {"error": f"Tickers not found: {missing}"}

    # Weighted averages (skip None values — weight redistributed implicitly)
    def wavg(field):
        vals = [(w, data[t][field]) for t, w in zip(tickers, w_fracs) if data[t].get(field) is not None]
        if not vals:
            return None
        total = sum(w for w, v in vals)
        return round(sum(w * v for w, v in vals) / total, 2) if total else None

    sector_breakdown = {}
    for ticker, wt in zip(tickers, weights):
        sec = data[ticker]["sector"]
        sector_breakdown[sec] = sector_breakdown.get(sec, 0) + wt

    holdings = [
        {"ticker": t, "name": data[t]["name"], "sector": data[t]["sector"],
         "weight_pct": w, "pe_ratio": data[t]["pe_ratio"],
         "fcf_margin_pct": data[t]["fcf_margin_pct"], "roe_pct": data[t]["roe_pct"]}
        for t, w in zip(tickers, weights)
    ]

    return {
        "portfolio_summary": {
            "weighted_avg_pe": wavg("pe_ratio"),
            "weighted_avg_ev_ebitda": wavg("ev_ebitda"),
            "weighted_avg_fcf_margin_pct": wavg("fcf_margin_pct"),
            "weighted_avg_roe_pct": wavg("roe_pct"),
            "weighted_avg_debt_ebitda": wavg("debt_ebitda"),
        },
        "sector_breakdown_pct": sector_breakdown,
        "holdings": holdings,
        "interpretation": {
            "quality_score": "High" if (wavg("fcf_margin_pct") or 0) > 20 and (wavg("debt_ebitda") or 99) < 2 else
                             "Medium" if (wavg("fcf_margin_pct") or 0) > 10 else "Low",
            "note": "Metrics are fundamental (not price-return based). "
                    "For price-based Sharpe/volatility analysis, see the Portfolio Dashboard project.",
        },
    }


# ── Tool registry (used by app.py) ────────────────────────────────────────────

TOOL_FUNCTIONS = {
    "screen_companies": screen_companies,
    "get_company_profile": get_company_profile,
    "estimate_fair_value": estimate_fair_value,
    "compare_peers": compare_peers,
    "assess_credit_health": assess_credit_health,
    "get_portfolio_metrics": get_portfolio_metrics,
}

TOOL_DEFINITIONS = [
    {
        "name": "screen_companies",
        "description": (
            "Screen the 10-company database for quality companies using fundamental filters: "
            "FCF margin, leverage (Debt/EBITDA), ROE, and sector. "
            "Use this when the user asks to 'find', 'screen', or 'filter' companies meeting "
            "quality criteria — e.g. 'low leverage tech companies' or 'high FCF margin stocks'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "min_fcf_margin": {"type": "number", "description": "Minimum FCF margin % (e.g. 15 for 15%). Default 0."},
                "max_debt_ebitda": {"type": "number", "description": "Maximum Debt/EBITDA ratio (e.g. 2.0). Default no limit."},
                "sector": {"type": "string", "description": "Filter to sector: 'Technology', 'Financials', 'Healthcare', 'Consumer Staples'. Omit for all."},
                "min_roe": {"type": "number", "description": "Minimum ROE % (e.g. 20 for 20%). Default 0."},
            },
            "required": [],
        },
    },
    {
        "name": "get_company_profile",
        "description": (
            "Get the full fundamental financial profile for a single company: "
            "TTM revenue, net income, EBITDA, FCF, margins, valuation multiples (P/E, EV/EBITDA), "
            "ROE, ROA, and 5-year income statement history. "
            "Use when the user asks about a specific company's financials, metrics, or performance."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker symbol (e.g. 'AAPL', 'MSFT', 'NVDA'). Available: AAPL, MSFT, GOOGL, AMZN, NVDA, JPM, V, JNJ, KO, WMT."},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "estimate_fair_value",
        "description": (
            "Run a simplified 5-year unlevered DCF to estimate a company's fair value per share. "
            "Computes projected FCF streams, discounts them at the WACC, adds a Gordon Growth "
            "terminal value, and outputs an implied share price with BUY/HOLD/SELL signal. "
            "Use when the user asks for a valuation, fair value estimate, or price target."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker symbol."},
                "revenue_growth_pct": {"type": "number", "description": "Annual revenue growth rate % (e.g. 8 for 8%). Default 7."},
                "ebit_margin_pct": {"type": "number", "description": "EBIT margin % (e.g. 25 for 25%). Default 25."},
                "wacc_pct": {"type": "number", "description": "Weighted average cost of capital % (e.g. 10 for 10%). Default 10."},
                "terminal_growth_pct": {"type": "number", "description": "Terminal growth rate % — must be less than WACC (e.g. 2.5 for 2.5%). Default 2.5."},
                "tax_rate_pct": {"type": "number", "description": "Effective tax rate %. Default 21."},
                "da_pct_of_revenue": {"type": "number", "description": "D&A as % of revenue. Default 3."},
                "capex_pct_of_revenue": {"type": "number", "description": "Capex as % of revenue. Default 3."},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "compare_peers",
        "description": (
            "Generate a side-by-side peer comparison table for multiple companies, "
            "showing FCF margin, EBITDA margin, P/E, EV/EBITDA, Debt/EBITDA, ROE, ROA, "
            "and revenue CAGR. Use when the user wants to compare companies, "
            "evaluate relative value, or understand how a company ranks within its sector."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of ticker symbols to compare (e.g. ['AAPL', 'MSFT', 'GOOGL']).",
                },
            },
            "required": ["tickers"],
        },
    },
    {
        "name": "assess_credit_health",
        "description": (
            "Assess the credit quality and balance sheet risk of a company. "
            "Returns Debt/EBITDA, FCF-to-debt coverage, and a risk tier: "
            "LOW RISK / INVESTMENT GRADE / MODERATE RISK / ELEVATED RISK / DISTRESSED. "
            "Use when the user asks about financial risk, leverage, debt load, credit quality, "
            "or ability to service debt."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker symbol."},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "get_portfolio_metrics",
        "description": (
            "Compute weighted-average fundamental metrics for a portfolio of stocks "
            "(P/E, EV/EBITDA, FCF margin, ROE, leverage). "
            "Also shows sector diversification breakdown. "
            "Use when the user wants to analyze a portfolio composition, "
            "blend metrics, or assess the quality of a set of holdings."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of ticker symbols.",
                },
                "weights": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Portfolio weights as percentages summing to 100 (e.g. [50, 30, 20]).",
                },
            },
            "required": ["tickers", "weights"],
        },
    },
]


# ── OpenAI-compatible tool definitions (Groq / Ollama) ───────────────────────
# Same tools, reformatted: input_schema → parameters, wrapped in {"type":"function",...}
TOOL_DEFINITIONS_OAI = [
    {
        "type": "function",
        "function": {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["input_schema"],
        },
    }
    for t in TOOL_DEFINITIONS
]


# ── Smoke test ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 60)
    print("SMOKE TEST — all 6 finance tools")
    print("=" * 60)

    tests = [
        ("screen_companies", lambda: screen_companies(min_fcf_margin=15, max_debt_ebitda=2)),
        ("get_company_profile", lambda: get_company_profile("AAPL")),
        ("estimate_fair_value", lambda: estimate_fair_value("MSFT", revenue_growth_pct=10, ebit_margin_pct=42, wacc_pct=9)),
        ("compare_peers", lambda: compare_peers(["AAPL", "MSFT", "GOOGL"])),
        ("assess_credit_health", lambda: assess_credit_health("KO")),
        ("get_portfolio_metrics", lambda: get_portfolio_metrics(["AAPL", "MSFT", "JNJ"], [50, 30, 20])),
    ]

    for name, fn in tests:
        print(f"\n── {name} ──")
        try:
            result = fn()
            print(json.dumps(result, indent=2, default=str)[:600], "...")
            print("✓ OK")
        except Exception as e:
            print(f"✗ FAILED: {e}")
