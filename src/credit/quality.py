"""Data-quality checks on the spread. A spread you cannot trust is worse than none.

Each check returns pass / warn with the numbers behind it, so a reviewer can
see exactly why a company-year was flagged:

  * debt_vs_schedule  - reported debt vs the sum of the principal repayment
                        schedule in the debt footnote (should be close; gaps
                        come from commercial paper, discounts or finance leases)
  * debt_consistency  - the debt figure the model uses vs the balance-sheet
                        pieces (non-current + current + short-term), within 5%
  * margin_sanity     - adjusted EBITDA margin between -50% and 80%
  * years_available   - at least 4 fiscal years spread
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _nz(x):
    return 0.0 if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)


def run(wide_df: pd.DataFrame, metrics: pd.DataFrame) -> pd.DataFrame:
    out = []
    m_idx = metrics.set_index(["ticker", "fy_end"])
    for _, w in wide_df.iterrows():
        key = (w["ticker"], w["fy_end"])
        m = m_idx.loc[key]
        sched_cols = ["maturity_y1", "maturity_y2", "maturity_y3", "maturity_y4", "maturity_y5", "maturity_after_y5"]
        sched = sum(_nz(w.get(c)) for c in sched_cols)
        # the footnote schedule covers term debt only, so compare it with debt excluding
        # short-term borrowings / commercial paper
        term_debt = m["reported_debt"] - _nz(w.get("short_term_borrowings"))
        if sched > 0 and term_debt > 0:
            gap = term_debt / sched - 1
            complete = pd.notna(w.get("maturity_after_y5"))
            status = ("pass" if abs(gap) <= 0.15 else "warn") if complete else "info"
            note = "" if complete else " - schedule has no 'after year 5' line, so it is partial"
            out.append({"ticker": key[0], "fy_end": key[1], "check": "debt_vs_schedule", "status": status,
                        "detail": f"term debt {term_debt / 1e6:,.0f}m vs schedule {sched / 1e6:,.0f}m ({gap:+.0%}){note}"})
        # cross-check the debt figure the model USES against the balance-sheet pieces
        used, nc = m["reported_debt"], w.get("lt_debt_noncurrent")
        if pd.notna(w.get("debt_current")):
            cur = w.get("debt_current")
        else:
            cur = _nz(w.get("lt_debt_current")) + _nz(w.get("short_term_borrowings"))
        if pd.notna(nc) and used:
            gap = (nc + cur) / used - 1
            out.append({"ticker": key[0], "fy_end": key[1], "check": "debt_consistency",
                        "status": "pass" if abs(gap) <= 0.05 else "warn",
                        "detail": f"non-current + current {(nc + cur) / 1e6:,.0f}m vs debt used {used / 1e6:,.0f}m ({gap:+.1%})"})
        margin = m["ebitda_margin"]
        out.append({"ticker": key[0], "fy_end": key[1], "check": "margin_sanity",
                    "status": "pass" if -50 <= margin <= 80 else "warn", "detail": f"adj. EBITDA margin {margin:.1f}%"})
    for tk, g in wide_df.groupby("ticker"):
        out.append({"ticker": tk, "fy_end": g["fy_end"].max(), "check": "years_available",
                    "status": "pass" if len(g) >= 4 else "warn", "detail": f"{len(g)} fiscal years"})
    return pd.DataFrame(out)
