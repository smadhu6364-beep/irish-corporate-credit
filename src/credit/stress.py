"""Downside case, debt capacity and refinancing (maturity wall).

A bank does not lend on the base case alone. Three questions are answered here:

1. Downside case: if EBITDA falls and refinancing costs rise, where do leverage
   and interest cover land, and does the financial risk profile drop?
   Default scenario (editable): EBITDA -20%, and every bond or loan maturing in
   the next 24 months is refinanced 200 bp (2 percentage points) more expensively.
2. Headroom: how far can EBITDA fall before net leverage hits 3.5x, a common
   maintenance-covenant level in investment-grade revolving credit facilities?
   And how much more debt could the company carry at 3.0x?
3. Refinancing: compare debt due in the next 1-2 years with the cash the company
   has plus the free cash flow it generates (sources vs uses).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .scorecard import CATEGORIES, debt_ebitda_category, ffo_debt_category


@dataclass(frozen=True)
class Scenario:
    name: str = "downside"
    ebitda_shock: float = -0.20      # -20% adjusted EBITDA
    refi_spread_bp: float = 200      # extra cost on debt maturing within 24 months
    covenant_net_leverage: float = 3.5
    capacity_leverage: float = 3.0


def _nz(x: float) -> float:
    return 0.0 if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)


def run(metrics: pd.DataFrame, wide_df: pd.DataFrame, sc: Scenario = Scenario()) -> pd.DataFrame:
    latest_m = metrics.sort_values("fy_end").groupby("ticker").tail(1).set_index("ticker")
    latest_w = wide_df.sort_values("fy_end").groupby("ticker").tail(1).set_index("ticker")
    rows = []
    for tk, m in latest_m.iterrows():
        w = latest_w.loc[tk]
        due_24m = _nz(w.get("maturity_y1")) + _nz(w.get("maturity_y2"))
        adj_debt, ebitda, cash = m["adj_debt"], m["adj_ebitda"], m["cash"]

        s_ebitda = ebitda * (1 + sc.ebitda_shock)
        extra_interest = due_24m * sc.refi_spread_bp / 10_000
        s_interest = m["interest"] + extra_interest
        # FFO falls by the EBITDA loss and the extra interest (taxes held flat: conservative)
        s_ffo = m["ffo"] - (ebitda - s_ebitda) - extra_interest

        s_lev = adj_debt / s_ebitda if s_ebitda > 0 else np.inf
        s_ffo_debt = s_ffo / adj_debt * 100 if adj_debt else np.inf
        base_cat = max(ffo_debt_category(m["ffo_to_debt"] if np.isfinite(m["ffo_to_debt"]) else 999),
                       debt_ebitda_category(m["debt_to_ebitda"]))
        s_cat = max(ffo_debt_category(s_ffo_debt if np.isfinite(s_ffo_debt) else 999),
                    debt_ebitda_category(s_lev))

        net_debt = adj_debt - cash
        # EBITDA fall that takes net leverage to the covenant level
        breakeven_drop = (1 - net_debt / (sc.covenant_net_leverage * ebitda)) * 100 if ebitda > 0 else np.nan
        capacity = sc.capacity_leverage * ebitda - adj_debt

        sources = cash + max(_nz(m["focf"]), 0.0)
        rows.append({
            "ticker": tk, "fy_end": m["fy_end"], "scenario": sc.name,
            "base_debt_to_ebitda": m["debt_to_ebitda"], "stress_debt_to_ebitda": s_lev,
            "base_ffo_to_debt": m["ffo_to_debt"], "stress_ffo_to_debt": s_ffo_debt,
            "base_ebitda_cover": m["ebitda_interest_cover"], "stress_ebitda_cover": s_ebitda / s_interest if s_interest else np.inf,
            "base_profile": CATEGORIES[base_cat - 1], "stress_profile": CATEGORIES[s_cat - 1],
            "notches_down": s_cat - base_cat,
            "ebitda_drop_to_3_5x_net_pct": breakeven_drop,
            "debt_capacity_at_3x": capacity,
            "debt_due_12m": _nz(w.get("maturity_y1")), "debt_due_24m": due_24m,
            "liquidity_sources": sources,
            "sources_to_24m_maturities": sources / due_24m if due_24m else np.inf,
            "maturity_y1": _nz(w.get("maturity_y1")), "maturity_y2": _nz(w.get("maturity_y2")),
            "maturity_y3": _nz(w.get("maturity_y3")), "maturity_y4": _nz(w.get("maturity_y4")),
            "maturity_y5": _nz(w.get("maturity_y5")), "maturity_after_y5": _nz(w.get("maturity_after_y5")),
        })
    return pd.DataFrame(rows).sort_values("ebitda_drop_to_3_5x_net_pct")
