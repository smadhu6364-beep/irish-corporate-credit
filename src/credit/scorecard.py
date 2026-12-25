"""Financial risk profile, mapped to S&P's published core-ratio bands.

S&P's Corporate Methodology rates the financial side of a company on two core
ratios, FFO/debt and debt/EBITDA, using the "standard volatility" table below
(medial volatility and low volatility tables exist for steadier sectors; we
use the standard one for everyone, which is the conservative choice).

    category           FFO/debt (%)   debt/EBITDA (x)
    1 minimal            > 60            < 1.5
    2 modest            45 - 60        1.5 - 2
    3 intermediate      30 - 45          2 - 3
    4 significant       20 - 30          3 - 4
    5 aggressive        12 - 20          4 - 5
    6 highly leveraged    < 12            > 5

How this project combines them (our rule, stated so it can be challenged):
  * use a 3-year average where 3 years exist (agencies look through one-off years)
  * if the two ratios point to different categories, take the weaker one
This gives a financial risk profile only. A full rating also needs the
business risk profile (industry risk, competitive position) and modifiers,
which need judgement and are not scored here.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CATEGORIES = ["minimal", "modest", "intermediate", "significant", "aggressive", "highly leveraged"]
FFO_DEBT_FLOORS = [60, 45, 30, 20, 12]       # category i if FFO/debt > floor[i]
DEBT_EBITDA_CAPS = [1.5, 2, 3, 4, 5]         # category i if debt/EBITDA < cap[i]


def ffo_debt_category(x: float) -> int:
    if x is None or np.isnan(x):
        return np.nan
    for i, floor in enumerate(FFO_DEBT_FLOORS):
        if x > floor:
            return i + 1
    return 6


def debt_ebitda_category(x: float) -> int:
    if x is None or np.isnan(x):
        return np.nan
    if x < 0:  # negative EBITDA: leverage is not meaningful, treat as weakest
        return 6
    for i, cap in enumerate(DEBT_EBITDA_CAPS):
        if x < cap:
            return i + 1
    return 6


def score(metrics: pd.DataFrame) -> pd.DataFrame:
    """One row per company: latest year, 3-year averages and the financial risk profile."""
    out = []
    for tk, g in metrics.sort_values("fy_end").groupby("ticker"):
        last = g.iloc[-1]
        last3 = g.tail(3)
        ffo3 = last3["ffo_to_debt"].replace(np.inf, 999).mean()
        lev3 = last3["debt_to_ebitda"].mean()
        c_ffo, c_lev = ffo_debt_category(ffo3), debt_ebitda_category(lev3)
        cat = int(np.nanmax([c_ffo, c_lev])) if not (np.isnan(c_ffo) and np.isnan(c_lev)) else np.nan
        out.append({
            "ticker": tk, "fy_end": last["fy_end"], "years_used": len(last3),
            "debt_to_ebitda_latest": last["debt_to_ebitda"], "ffo_to_debt_latest": last["ffo_to_debt"],
            "debt_to_ebitda_3y": lev3, "ffo_to_debt_3y": ffo3,
            "cat_ffo_debt": c_ffo, "cat_debt_ebitda": c_lev,
            "financial_risk_category": cat,
            "financial_risk_profile": CATEGORIES[cat - 1] if not np.isnan(cat) else "n/a",
            "ratios_disagree": c_ffo != c_lev,
        })
    return pd.DataFrame(out).sort_values(["financial_risk_category", "debt_to_ebitda_3y"])
