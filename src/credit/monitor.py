"""Early-warning signals and between-review monitoring.

Banks review most corporate credits once a year. Problems often show up
earlier: in a 10-Q, a new bond issue, or a sharp drop in cash flow. Two
monitors run here:

1. Year-on-year early-warning flags on the annual spread (thresholds are ours,
   chosen to be in line with common bank watch-list triggers):
     - adjusted leverage up by 0.5x or more
     - FFO/debt down by 10 percentage points or more
     - EBITDA interest cover below 4x, or down 25% or more
     - negative free operating cash flow
     - debt due in 24 months larger than cash + free cash flow
     - negative equity
2. Quarter monitor: total borrowings in the latest 10-Q compared with the last
   10-K. A rise of 25% or more is flagged as a material change that a once-a-year
   review would not see until the next annual cycle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .metrics import build_debt
from .spread import latest_quarter_debt_inputs


def annual_flags(metrics: pd.DataFrame, stress_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    stress_idx = stress_df.set_index("ticker")
    for tk, g in metrics.sort_values("fy_end").groupby("ticker"):
        if len(g) < 2:
            continue
        cur, prev = g.iloc[-1], g.iloc[-2]
        flags = []
        d_lev = cur["debt_to_ebitda"] - prev["debt_to_ebitda"]
        if d_lev >= 0.5:
            flags.append(f"leverage up {d_lev:+.1f}x to {cur['debt_to_ebitda']:.1f}x")
        # materiality: a fall only matters once the ratio is out of the strongest band
        if np.isfinite(cur["ffo_to_debt"]) and np.isfinite(prev["ffo_to_debt"]):
            d_ffo = cur["ffo_to_debt"] - prev["ffo_to_debt"]
            if d_ffo <= -10 and cur["ffo_to_debt"] < 60:
                flags.append(f"FFO/debt down {d_ffo:.0f}pp to {cur['ffo_to_debt']:.0f}%")
        cov, pcov = cur["ebitda_interest_cover"], prev["ebitda_interest_cover"]
        if cov < 4:
            flags.append(f"interest cover low ({cov:.1f}x)")
        elif pcov and cov < 10 and cov / pcov - 1 <= -0.25:
            flags.append(f"interest cover down {100 * (cov / pcov - 1):.0f}% to {cov:.1f}x")
        if cur["focf"] < 0:
            flags.append("negative free operating cash flow")
        s = stress_idx.loc[tk]
        if s["debt_due_24m"] > 0 and s["sources_to_24m_maturities"] < 1:
            flags.append(f"24-month maturities exceed cash + FOCF ({s['sources_to_24m_maturities']:.2f}x)")
        if cur["equity"] < 0:
            flags.append("negative equity")
        rows.append({"ticker": tk, "fy_end": cur["fy_end"], "n_flags": len(flags), "flags": "; ".join(flags)})
    return pd.DataFrame(rows).sort_values("n_flags", ascending=False)


def quarter_monitor(facts_by_ticker: dict[str, dict], metrics: pd.DataFrame, threshold: float = 0.25) -> pd.DataFrame:
    latest = metrics.sort_values("fy_end").groupby("ticker").tail(1).set_index("ticker")
    rows = []
    for tk, facts in facts_by_ticker.items():
        fy_end = latest.loc[tk, "fy_end"]
        annual_debt = latest.loc[tk, "reported_debt"]
        q_end, values, accn = latest_quarter_debt_inputs(facts, after=fy_end)
        if q_end is None:
            rows.append({"ticker": tk, "fy_end": fy_end, "quarter_end": None, "annual_debt": annual_debt,
                         "quarter_debt": np.nan, "change_pct": np.nan, "material_change": False,
                         "accession": None, "note": "no 10-Q filed since the last 10-K"})
            continue
        q_debt, method = build_debt(values)
        if annual_debt:
            change = (q_debt / annual_debt - 1) * 100
        else:
            change = np.inf if q_debt > 0 else 0.0
        material = bool(change >= threshold * 100)
        note = (f"debt moved from {annual_debt / 1e6:,.0f}m to {q_debt / 1e6:,.0f}m" if material
                else "no material change")
        rows.append({"ticker": tk, "fy_end": fy_end, "quarter_end": q_end, "annual_debt": annual_debt,
                     "quarter_debt": q_debt, "change_pct": change, "material_change": material,
                     "accession": accn, "note": note, "quarter_debt_method": method})
    return pd.DataFrame(rows).sort_values("change_pct", ascending=False)
