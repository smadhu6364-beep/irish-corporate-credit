"""Credit metrics with rating-agency style adjustments.

Why adjust at all? Reported numbers are not comparable across companies:
one company leases its offices, another owns them; one books a large
goodwill write-off in a bad year. Agencies (S&P, Moody's) adjust the
statements so that leverage means the same thing for every issuer. The
adjustments here follow the main S&P conventions that can be computed
from filed XBRL data:

  Adjusted debt   = reported debt (incl. finance leases) + operating lease liabilities
  Adjusted EBITDA = EBIT + D&A + non-cash impairments + acquired in-process R&D
                    written off (a one-off purchase price, paid in investing cash flow)
                    + operating lease cost
  Interest        = interest expense + implied interest on operating leases
                    (lease liability x weighted average lease discount rate)
  FFO             = adjusted EBITDA - cash interest paid - lease interest - cash taxes paid

What is NOT adjusted (needs footnote reading, see README "limits"):
pension deficits, surplus-cash netting rules, hybrid securities,
non-recourse debt, guarantees and asset retirement obligations.

Every derived number carries a `*_method` column saying how it was built.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _v(row: pd.Series, key: str) -> float:
    val = row.get(key, np.nan)
    return np.nan if val is None else float(val)


def _ok(x: float) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def build_debt(row: dict | pd.Series) -> tuple[float, str]:
    """Total reported borrowings, using the most complete tag set available.

    Order: one combined tag > total incl. finance leases > long-term incl.
    current portion + short-term borrowings > non-current + current pieces.
    """
    g = (lambda k: _v(row, k)) if isinstance(row, pd.Series) else (lambda k: float(row.get(k, np.nan)))
    stb = g("short_term_borrowings")
    stb = stb if _ok(stb) else 0.0
    if _ok(g("debt_combined")):
        return g("debt_combined"), "DebtLongtermAndShorttermCombinedAmount"
    if _ok(g("debt_and_leases_total")):
        return g("debt_and_leases_total"), "DebtAndCapitalLeaseObligations"
    if _ok(g("lt_debt_incl_current")):
        return g("lt_debt_incl_current") + stb, "long-term incl. current + short-term borrowings"
    if _ok(g("lt_debt_noncurrent")):
        if _ok(g("debt_current")):
            return g("lt_debt_noncurrent") + g("debt_current"), "non-current + DebtCurrent"
        cur = g("lt_debt_current")
        return g("lt_debt_noncurrent") + (cur if _ok(cur) else 0.0) + stb, "non-current + current portion + short-term"
    return 0.0, "no debt tagged in 10-K (treated as debt-free)"


def _first(*vals: float) -> tuple[float, int]:
    for i, x in enumerate(vals):
        if _ok(x):
            return x, i
    return np.nan, -1


def compute(wide_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, r in wide_df.iterrows():
        o = {"ticker": r["ticker"], "fy_end": r["fy_end"]}
        revenue = _v(r, "revenue")

        # --- EBIT -------------------------------------------------------
        int_gross, int_src = _first(_v(r, "interest_expense_gross"), _v(r, "interest_expense_net"))
        if _ok(_v(r, "operating_income")):
            ebit, o["ebit_method"] = _v(r, "operating_income"), "operating income"
        else:
            ebit = _v(r, "pretax_income") + (int_gross if _ok(int_gross) else 0.0)
            o["ebit_method"] = "pre-tax income + interest (no operating income tag)"

        # --- D&A ----------------------------------------------------------
        dep, amo = _v(r, "depreciation"), _v(r, "amortization")
        parts = (dep if _ok(dep) else 0.0) + (amo if _ok(amo) else 0.0)
        if _ok(_v(r, "da_total")) and _v(r, "da_total") >= parts:
            da, o["da_method"] = _v(r, "da_total"), "total D&A tag"
        elif _ok(_v(r, "da_total")):
            # some filers put depreciation only in the "total" tag (Jazz: 42m vs 655m amortisation)
            da, o["da_method"] = parts, "depreciation + amortisation (total tag smaller than the parts)"
        else:
            da = parts
            o["da_method"] = "depreciation + amortisation" if _ok(dep) and _ok(amo) else "partial (one of depreciation/amortisation missing)"

        # --- impairments (largest of overlapping tags, to avoid double counting)
        gw, it = _v(r, "impairment_goodwill"), _v(r, "impairment_intangible")
        imp_candidates = [_v(r, "impairment_asset"), _v(r, "impairment_gw_intang"),
                          (gw if _ok(gw) else 0.0) + (it if _ok(it) else 0.0)]
        impairment = max([x for x in imp_candidates if _ok(x)] or [0.0])
        iprd = _v(r, "acquired_iprd")
        iprd = iprd if _ok(iprd) and iprd > 0 else 0.0

        # --- leases -------------------------------------------------------
        lease_liab, _ = _first(_v(r, "op_lease_liability"),
                               (_v(r, "op_lease_liability_current") + _v(r, "op_lease_liability_noncurrent"))
                               if _ok(_v(r, "op_lease_liability_current")) else np.nan,
                               _v(r, "op_lease_liability_noncurrent"))
        lease_liab = lease_liab if _ok(lease_liab) else 0.0
        lease_cost = _v(r, "operating_lease_cost")
        lease_rate = _v(r, "lease_rate_pct")
        lease_rate = lease_rate if _ok(lease_rate) else 5.0  # fallback rate, flagged below
        lease_interest = lease_liab * lease_rate / 100
        if not _ok(lease_cost):
            # no lease-cost tag: approximate the annual cost by the year-1 share of the liability
            lease_cost = lease_liab * 0.25 if lease_liab else 0.0
            o["lease_method"] = "lease cost estimated (25% of liability)"
        else:
            o["lease_method"] = "reported lease cost"
        if not _ok(_v(r, "lease_rate_pct")):
            o["lease_method"] += "; lease rate assumed 5%"

        # --- debt -----------------------------------------------------------
        debt, o["debt_method"] = build_debt(r)
        if not _ok(_v(r, "total_assets")):
            # A 10-K has 3 years of income statement but only 2 years of balance sheet, so the
            # earliest year can have cash (from the cash-flow statement) but no balance sheet.
            # Missing debt there means "not reported", not "debt-free": leave it blank.
            debt, lease_liab = np.nan, np.nan
            o["debt_method"] = "no balance sheet for this year (income-statement comparatives only)"
        cash = _v(r, "cash")
        cash = cash if _ok(cash) else 0.0

        ebitda = ebit + da
        adj_ebitda = ebitda + impairment + iprd + lease_cost
        interest = (int_gross if _ok(int_gross) else 0.0) + lease_interest
        o["interest_method"] = ["gross interest expense", "net interest (gross not tagged)", "missing"][int_src] if int_src >= 0 else "missing"
        int_paid, ip_src = _first(_v(r, "interest_paid"), int_gross)
        tax_paid, tp_src = _first(_v(r, "taxes_paid"), _v(r, "tax_expense"))
        ffo = adj_ebitda - (int_paid if _ok(int_paid) else 0.0) - lease_interest - (tax_paid if _ok(tax_paid) else 0.0)
        o["ffo_method"] = ("cash interest" if ip_src == 0 else "interest expense") + " / " + ("cash taxes" if tp_src == 0 else "tax expense")

        cfo, capex = _v(r, "cfo"), _v(r, "capex")
        divs, buyb = _v(r, "dividends"), _v(r, "buybacks")
        focf = cfo - (capex if _ok(capex) else 0.0)
        dcf = focf - (divs if _ok(divs) else 0.0) - (buyb if _ok(buyb) else 0.0)
        adj_debt = debt + lease_liab
        equity = _v(r, "equity")

        def ratio(a: float, b: float) -> float:
            return a / b if _ok(a) and _ok(b) and b not in (0, 0.0) else np.nan

        o.update({
            "revenue": revenue, "ebit": ebit, "da": da, "impairment_addback": impairment, "iprd_addback": iprd,
            "operating_lease_cost": lease_cost, "ebitda_reported": ebitda, "adj_ebitda": adj_ebitda,
            "reported_debt": debt, "lease_liability": lease_liab, "adj_debt": adj_debt, "cash": cash,
            "net_adj_debt": adj_debt - cash, "interest": interest, "lease_interest": lease_interest,
            "ffo": ffo, "cfo": cfo, "capex": capex, "focf": focf, "dcf": dcf, "equity": equity,
            # core ratios (S&P core: FFO/debt and debt/EBITDA)
            "debt_to_ebitda": ratio(adj_debt, adj_ebitda),
            "net_debt_to_ebitda": ratio(adj_debt - cash, adj_ebitda),
            "ffo_to_debt": ratio(ffo, adj_debt) * 100 if adj_debt else np.inf,
            # supplementary ratios
            "cfo_to_debt": ratio(cfo, adj_debt) * 100 if adj_debt else np.inf,
            "focf_to_debt": ratio(focf, adj_debt) * 100 if adj_debt else np.inf,
            "dcf_to_debt": ratio(dcf, adj_debt) * 100 if adj_debt else np.inf,
            "ebitda_interest_cover": ratio(adj_ebitda, interest),
            "ebit_interest_cover": ratio(ebit, interest),
            "debt_to_capital": ratio(adj_debt, adj_debt + equity) * 100,
            "ebitda_margin": ratio(adj_ebitda, revenue) * 100,
            "current_ratio": ratio(_v(r, "current_assets"), _v(r, "current_liabilities")),
        })
        rows.append(o)
    return pd.DataFrame(rows)
