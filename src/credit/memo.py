"""Credit memo writer: one markdown memo per company plus a portfolio summary.

The memo follows the usual order of a bank credit paper: recommendation,
snapshot, financial risk, cash flow and capital allocation, liquidity and
maturities, downside case, early warnings, questions for the committee, and the
data trail. The recommendation is rule-based (rules printed in each memo) so
it is repeatable and can be challenged, not a black box.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _m(x: float) -> str:
    """Format a USD amount in millions."""
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "n/a"
    return f"{x / 1e6:,.0f}"


def _x(x: float, d: int = 1, suffix: str = "x") -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "n/a"
    if not np.isfinite(x):
        return "no debt" if suffix == "%" else "n/m"
    return f"{x:,.{d}f}{suffix}"


def _headroom(x: float) -> str:
    """EBITDA fall (%) before net leverage reaches 3.5x, in words a committee reads."""
    if x is None or not np.isfinite(x):
        return "n/a"
    if x <= 0:
        return "already above 3.5x"
    if x >= 100:
        return "net cash"
    return f"{x:.0f}%"


def _debt_change(change_pct: float, annual: float, quarter: float) -> str:
    """Change in reported debt from the last 10-K to the latest 10-Q."""
    if change_pct is None or (isinstance(change_pct, float) and np.isnan(change_pct)):
        return "no 10-Q yet"
    if not np.isfinite(change_pct):
        return f"new debt {_m(quarter)}m" if quarter and quarter > 0 else "n/m"
    if abs(change_pct) < 0.5:
        return "0%"
    return f"{'+' if change_pct > 0 else ''}{change_pct:,.0f}%"


def pro_forma_leverage(quarter_debt: float, last: pd.Series) -> float:
    """Latest 10-Q debt plus the last annual lease liability, over last annual adjusted EBITDA."""
    lease = last["lease_liability"] if pd.notna(last["lease_liability"]) else 0.0
    return (quarter_debt + lease) / last["adj_ebitda"] if last["adj_ebitda"] > 0 else np.nan


def recommendation(score_row: pd.Series, stress_row: pd.Series, n_flags: int, q_row: pd.Series | None) -> tuple[str, list[str]]:
    reasons = []
    cat = score_row["financial_risk_category"]
    material_q = q_row is not None and bool(q_row.get("material_change"))
    drop = stress_row["ebitda_drop_to_3_5x_net_pct"]
    if cat >= 5:
        reasons.append(f"financial risk profile is {score_row['financial_risk_profile']}")
    if np.isfinite(drop) and drop < 20:
        reasons.append(f"EBITDA can fall only {drop:.0f}% before net leverage reaches 3.5x" if drop > 0
                       else "net leverage is already above 3.5x")
    if material_q:
        reasons.append(f"borrowing changed materially after the last 10-K ({q_row['note']})")
    if n_flags >= 2:
        reasons.append(f"{n_flags} early-warning flags")
    if reasons:
        return "CAUTIOUS - review before new money", reasons
    soft = []
    if cat == 4:
        soft.append("financial risk profile is significant")
    if n_flags == 1:
        soft.append("one early-warning flag")
    if stress_row["notches_down"] >= 2:
        soft.append(f"downside case moves the profile down {int(stress_row['notches_down'])} categories")
    if soft:
        return "SUPPORTIVE WITH CONDITIONS", soft
    return "SUPPORTIVE", ["profile intermediate or better, headroom above 20%, no material flags"]


def committee_questions(m_last: pd.Series, s: pd.Series, flags: str, q_row: pd.Series | None) -> list[str]:
    qs = []
    if q_row is not None and q_row.get("material_change"):
        qs.append("What was the new borrowing used for, and what is pro-forma leverage including the acquired EBITDA?")
    if "leverage up" in flags:
        qs.append("Is the rise in leverage from new debt or lower EBITDA, and what is management's deleveraging target and timeline?")
    if "interest cover" in flags:
        qs.append("How much of the debt is floating rate, and what hedging is in place?")
    if s["sources_to_24m_maturities"] < 1.5:
        qs.append("Which committed bank lines (revolver size, maturity, covenants) back the next 24 months of maturities?")
    if m_last["dcf_to_debt"] < 0:
        qs.append("Shareholder payouts exceed free cash flow: will dividends or buybacks be cut if EBITDA falls?")
    if m_last["impairment_addback"] > 0.1 * max(m_last["adj_ebitda"], 1):
        qs.append("Large impairments were added back to EBITDA: are they truly one-off, or a sign the acquired business is underperforming?")
    if m_last.get("iprd_addback", 0) > 0.1 * max(m_last["adj_ebitda"], 1):
        qs.append("Acquired R&D was written off and added back to EBITDA: is buying pipeline a recurring strategy (then it is a running cost), and what milestone payments are still owed?")
    if not qs:
        qs.append("What would change the business risk view (competition, regulation, customer concentration)?")
    return qs


def company_memo(tk: str, profile: dict, metrics: pd.DataFrame, score_row: pd.Series, stress_row: pd.Series,
                 flags_row: pd.Series | None, q_row: pd.Series | None, spread_long: pd.DataFrame) -> str:
    g = metrics[metrics["ticker"] == tk].sort_values("fy_end")
    last = g.iloc[-1]
    flags = flags_row["flags"] if flags_row is not None and isinstance(flags_row["flags"], str) else ""
    n_flags = int(flags_row["n_flags"]) if flags_row is not None else 0
    rec, reasons = recommendation(score_row, stress_row, n_flags, q_row)

    years = [str(d)[:7] for d in g["fy_end"]]
    def line(label, col, fmt):
        return f"| {label} | " + " | ".join(fmt(v) for v in g[col]) + " |"
    snapshot = "\n".join([
        "| USD m / ratio | " + " | ".join(years) + " |",
        "|---|" + "---|" * len(years),
        line("Revenue", "revenue", _m), line("Adjusted EBITDA", "adj_ebitda", _m),
        line("Adj. EBITDA margin", "ebitda_margin", lambda v: _x(v, 1, "%")),
        line("Adjusted debt (incl. leases)", "adj_debt", _m), line("Cash", "cash", _m),
        line("Debt / EBITDA", "debt_to_ebitda", _x), line("Net debt / EBITDA", "net_debt_to_ebitda", _x),
        line("FFO / debt", "ffo_to_debt", lambda v: _x(v, 0, "%")),
        line("FOCF / debt", "focf_to_debt", lambda v: _x(v, 0, "%")),
        line("EBITDA / interest", "ebitda_interest_cover", _x),
        line("Free operating cash flow", "focf", _m),
    ])
    payout = (last["cfo"] - last["capex"] - last["dcf"]) if np.isfinite(last["dcf"]) else np.nan
    mats = ["maturity_y1", "maturity_y2", "maturity_y3", "maturity_y4", "maturity_y5", "maturity_after_y5"]
    wall = " | ".join(_m(stress_row[c]) for c in mats)

    trail = spread_long[(spread_long["ticker"] == tk) & (spread_long["fy_end"] == last["fy_end"])]
    accns = sorted(trail["accession"].unique())
    q_text = "No 10-Q filed since the last 10-K." if q_row is None or pd.isna(q_row.get("quarter_end")) else (
        f"Latest 10-Q balance sheet ({q_row['quarter_end']}, accession {q_row['accession']}): reported debt "
        f"{_m(q_row['quarter_debt'])}m vs {_m(q_row['annual_debt'])}m at the {str(last['fy_end'])} year-end "
        f"({_debt_change(q_row['change_pct'], q_row['annual_debt'], q_row['quarter_debt'])}). "
        + (f"**Material change: the annual numbers above understate current leverage.** Pro-forma adjusted debt/EBITDA "
           f"with the 10-Q debt and last annual EBITDA (before any EBITDA the new money buys): "
           f"{_x(pro_forma_leverage(q_row['quarter_debt'], last))} vs {_x(last['debt_to_ebitda'])} at the year-end."
           if q_row["material_change"] else "No material change."))

    return f"""# Credit memo: {profile['name']} ({tk})

Generated from SEC filings. Fiscal year end {last['fy_end']}. Incorporated in Ireland (10-K cover page). {profile.get('sic_description') or ''}.

## Recommendation: {rec}
{chr(10).join('- ' + r for r in reasons)}

Rule used: CAUTIOUS if the profile is aggressive or worse, EBITDA headroom to 3.5x net leverage is under 20%, debt moved materially after the 10-K, or there are 2+ warning flags. SUPPORTIVE WITH CONDITIONS if the profile is significant, there is one flag, or the downside case drops the profile 2+ categories. Otherwise SUPPORTIVE.

## Snapshot
{snapshot}

## Financial risk profile: {score_row['financial_risk_profile']} (category {int(score_row['financial_risk_category'])} of 6)
- 3-year average debt/EBITDA {_x(score_row['debt_to_ebitda_3y'])} -> category {score_row['cat_debt_ebitda']}; FFO/debt {_x(score_row['ffo_to_debt_3y'], 0, '%')} -> category {score_row['cat_ffo_debt']} (S&P standard-volatility bands; weaker of the two used).
- Debt/capital {_x(last['debt_to_capital'], 0, '%')}; EBIT/interest {_x(last['ebit_interest_cover'])}.
- This is the financial half of a rating only. Business risk (market position, industry cyclicality, diversification) is not scored and can move the final view by several notches either way.

## Cash flow and capital allocation (latest year, USD m)
Operating cash flow {_m(last['cfo'])}, capex {_m(last['capex'])}, free operating cash flow {_m(last['focf'])}; dividends and buybacks {_m(payout)}; discretionary cash flow after payouts {_m(last['dcf'])} ({_x(last['dcf_to_debt'], 0, '%')} of debt).

## Liquidity and maturities (USD m)
| Year 1 | Year 2 | Year 3 | Year 4 | Year 5 | After 5 |
|---|---|---|---|---|---|
| {wall} |

Cash {_m(last['cash'])} + positive free cash flow = sources of {_m(stress_row['liquidity_sources'])}m against {_m(stress_row['debt_due_24m'])}m due within 24 months ({_x(stress_row['sources_to_24m_maturities'], 2)} cover). Undrawn committed bank lines are not in XBRL data and would add to sources.

## Downside case (EBITDA -20%, debt due in 24 months refinanced +200 bp)
- Debt/EBITDA {_x(stress_row['base_debt_to_ebitda'])} -> {_x(stress_row['stress_debt_to_ebitda'])}; FFO/debt {_x(stress_row['base_ffo_to_debt'], 0, '%')} -> {_x(stress_row['stress_ffo_to_debt'], 0, '%')}; EBITDA/interest {_x(stress_row['base_ebitda_cover'])} -> {_x(stress_row['stress_ebitda_cover'])}.
- Latest-year profile {stress_row['base_profile']} -> {stress_row['stress_profile']} under stress.
- EBITDA headroom before net leverage reaches 3.5x: {_headroom(stress_row['ebitda_drop_to_3_5x_net_pct'])}. Extra debt capacity at 3.0x adjusted leverage: {_m(stress_row['debt_capacity_at_3x'])}m.

## Early warnings
- Annual: {flags or 'none'}
- Since the last 10-K: {q_text}

## Questions for the credit committee
{chr(10).join('- ' + q for q in committee_questions(last, stress_row, flags, q_row))}

## Data trail
- How numbers were built: EBIT = {last['ebit_method']}; D&A = {last['da_method']}; interest = {last['interest_method']}; debt = {last['debt_method']}; leases = {last['lease_method']}; FFO = {last['ffo_method']}.
- Filings used for the latest year: {', '.join(accns)} (search at https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={profile['cik']}).
- Every input with its XBRL tag and accession number is in `data/processed/spread_long.csv`.
"""


def portfolio_summary(scores: pd.DataFrame, stress_df: pd.DataFrame, flags: pd.DataFrame, quarter: pd.DataFrame,
                      recs: dict[str, str], profiles: dict[str, dict], runtime_s: float, n_facts: int,
                      metrics: pd.DataFrame | None = None) -> str:
    s = scores.merge(stress_df[["ticker", "stress_profile", "ebitda_drop_to_3_5x_net_pct", "sources_to_24m_maturities"]], on="ticker")
    s = s.merge(flags[["ticker", "flags"]], on="ticker", how="left").merge(
        quarter[["ticker", "material_change", "change_pct", "annual_debt", "quarter_debt"]], on="ticker", how="left")
    lines = ["| Company | FY end | Debt/EBITDA (3y) | FFO/debt (3y) | Financial risk | Under stress | EBITDA drop to 3.5x | Debt since 10-K | Recommendation |",
             "|---|---|---|---|---|---|---|---|---|"]
    for _, r in s.iterrows():
        q = _debt_change(r["change_pct"], r["annual_debt"], r["quarter_debt"])
        if r["material_change"] is True:
            q = f"**{q}**"
        lines.append(f"| {profiles[r['ticker']]['name']} ({r['ticker']}) | {str(r['fy_end'])} | {_x(r['debt_to_ebitda_3y'])} | "
                     f"{_x(r['ffo_to_debt_3y'], 0, '%')} | {r['financial_risk_profile']} | {r['stress_profile']} | "
                     f"{_headroom(r['ebitda_drop_to_3_5x_net_pct'])} | {q} | {recs[r['ticker']]} |")
    counts = pd.Series(recs).value_counts()
    material = quarter[quarter["material_change"] == True].copy()  # noqa: E712
    if metrics is not None:
        last = metrics.sort_values("fy_end").groupby("ticker").tail(1).set_index("ticker")
        material["pro_forma_debt_to_ebitda"] = [pro_forma_leverage(r["quarter_debt"], last.loc[r["ticker"]]) for _, r in material.iterrows()]
        material["annual_debt_to_ebitda"] = [last.loc[t, "debt_to_ebitda"] for t in material["ticker"]]
    else:
        material["pro_forma_debt_to_ebitda"] = material["annual_debt_to_ebitda"] = np.nan
    return f"""# Portfolio credit summary: {len(scores)} Irish-incorporated SEC filers

Run time from cached filings: {runtime_s:.1f} seconds for {len(scores)} companies ({n_facts:,} spread values, each traced to a filing).

Recommendations: {', '.join(f'{k}: {v}' for k, v in counts.items())}.

## Changes since the last annual report (10-Q monitor)
{chr(10).join(f"- {profiles[r['ticker']]['name']}: {r['note']} (quarter ending {r['quarter_end']}); pro-forma debt/EBITDA {_x(r['pro_forma_debt_to_ebitda'])} vs {_x(r['annual_debt_to_ebitda'])} at the year-end" for _, r in material.iterrows()) or '- none'}

## Ranking (strongest financial risk profile first)
{chr(10).join(lines)}

Financial risk uses S&P's standard-volatility bands on 3-year averages; business risk is not scored. See README for method and limits.
"""
