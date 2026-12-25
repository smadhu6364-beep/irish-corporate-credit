"""Spreading: turn raw XBRL facts into one standard set of annual numbers per company.

"Spreading" is what a credit analyst does first: copy each company's statements
into the bank's standard template so companies can be compared line by line.
Companies tag the same item differently (Accenture reports `Revenues`, Medtronic
`RevenueFromContractWithCustomerExcludingAssessedTax`), so every field below has
an ordered list of candidate tags. The first tag that has a value for that
fiscal year wins, and the tag, filing (accession number) and filing date are
kept with the number. That gives a full audit trail: any figure in the output
can be found again in the company's own 10-K.

Rules for picking facts:
  * only 10-K / 10-K/A filings (audited annual numbers, not quarterly 10-Qs)
  * flows (revenue, cash flow) must cover roughly 12 months (340-380 days)
  * stocks (debt, cash) are taken at the fiscal year-end date
  * if a number was restated, the most recently filed value is used
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

FLOW, STOCK = "flow", "stock"


@dataclass(frozen=True)
class Field:
    name: str
    kind: str
    tags: tuple[str, ...]
    sign: int = 1  # -1 flips the sign (e.g. net interest reported as a negative number)


# Order matters: the most specific / most standard tag first.
FIELDS: tuple[Field, ...] = (
    Field("revenue", FLOW, ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")),
    Field("operating_income", FLOW, ("OperatingIncomeLoss",)),
    Field("pretax_income", FLOW, ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                                  "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                                  "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic")),
    Field("net_income", FLOW, ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic")),
    Field("da_total", FLOW, ("DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                             "DepreciationAndAmortization")),
    Field("depreciation", FLOW, ("Depreciation",)),
    Field("amortization", FLOW, ("AmortizationOfIntangibleAssets",)),
    Field("interest_expense_gross", FLOW, ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                                           "InterestAndDebtExpense")),
    Field("interest_expense_net", FLOW, ("InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet"), sign=-1),
    Field("interest_paid", FLOW, ("InterestPaidNet", "InterestPaid")),
    Field("taxes_paid", FLOW, ("IncomeTaxesPaidNet", "IncomeTaxesPaid")),
    Field("tax_expense", FLOW, ("IncomeTaxExpenseBenefit",)),
    Field("cfo", FLOW, ("NetCashProvidedByUsedInOperatingActivities",
                        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")),
    Field("capex", FLOW, ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")),
    Field("dividends", FLOW, ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends")),
    Field("buybacks", FLOW, ("PaymentsForRepurchaseOfCommonStock",)),
    Field("operating_lease_cost", FLOW, ("OperatingLeaseCost",)),
    # Non-cash impairments, added back to EBITDA (several overlapping tags; metrics takes the largest)
    Field("impairment_asset", FLOW, ("AssetImpairmentCharges",)),
    Field("impairment_gw_intang", FLOW, ("GoodwillAndIntangibleAssetImpairment",)),
    Field("impairment_goodwill", FLOW, ("GoodwillImpairmentLoss",)),
    Field("impairment_intangible", FLOW, ("ImpairmentOfIntangibleAssetsExcludingGoodwill",
                                          "ImpairmentOfIntangibleAssetsFinitelived")),
    # Acquired in-process R&D expensed on an asset acquisition (pharma): the purchase price of a
    # drug programme, paid once and shown in investing cash flow, so not part of running EBITDA
    Field("acquired_iprd", FLOW, ("ResearchAndDevelopmentAssetAcquiredOtherThanThroughBusinessCombinationWrittenOff",
                                  "ResearchAndDevelopmentInProcess")),
    Field("cash", STOCK, ("CashAndCashEquivalentsAtCarryingValue",
                          "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")),
    Field("total_assets", STOCK, ("Assets",)),
    Field("current_assets", STOCK, ("AssetsCurrent",)),
    Field("current_liabilities", STOCK, ("LiabilitiesCurrent",)),
    Field("equity", STOCK, ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity")),
    Field("goodwill", STOCK, ("Goodwill",)),
    # Debt building blocks (combined in build_debt below, so the logic is visible and testable)
    Field("debt_combined", STOCK, ("DebtLongtermAndShorttermCombinedAmount",)),
    Field("debt_and_leases_total", STOCK, ("DebtAndCapitalLeaseObligations",)),
    Field("lt_debt_incl_current", STOCK, ("LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "LongTermDebt")),
    Field("lt_debt_noncurrent", STOCK, ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations")),
    Field("debt_current", STOCK, ("DebtCurrent",)),
    Field("lt_debt_current", STOCK, ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent")),
    Field("short_term_borrowings", STOCK, ("ShortTermBorrowings", "CommercialPaper")),
    Field("op_lease_liability", STOCK, ("OperatingLeaseLiability",)),
    Field("op_lease_liability_current", STOCK, ("OperatingLeaseLiabilityCurrent",)),
    Field("op_lease_liability_noncurrent", STOCK, ("OperatingLeaseLiabilityNoncurrent",)),
    # Principal repayment schedule from the debt footnote (used for the maturity wall)
    Field("maturity_y1", STOCK, ("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",)),
    Field("maturity_y2", STOCK, ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",)),
    Field("maturity_y3", STOCK, ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",)),
    Field("maturity_y4", STOCK, ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",)),
    Field("maturity_y5", STOCK, ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive",)),
    Field("maturity_after_y5", STOCK, ("LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive",)),
)

LEASE_RATE_TAG = "OperatingLeaseWeightedAverageDiscountRatePercent"


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def annual_facts(facts: dict, tag: str, kind: str, unit: str = "USD") -> pd.DataFrame:
    """All annual 10-K values of one tag, one row per period end (latest filing wins)."""
    rows = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get(unit, [])
    keep = []
    for r in rows:
        if not str(r.get("form", "")).startswith("10-K"):
            continue
        if kind == FLOW:
            if "start" not in r or not 340 <= _days(r["start"], r["end"]) <= 380:
                continue
        elif "start" in r:  # a stock must be a point in time
            continue
        keep.append({"end": r["end"], "val": float(r["val"]), "accn": r["accn"], "filed": r["filed"], "tag": tag})
    if not keep:
        return pd.DataFrame(columns=["end", "val", "accn", "filed", "tag"])
    df = pd.DataFrame(keep).sort_values(["end", "filed"])
    return df.groupby("end", as_index=False).last()


def fiscal_year_ends(facts: dict, n_years: int = 5) -> list[str]:
    """Fiscal year-end dates, taken from the 12-month revenue / cash-flow periods in 10-Ks."""
    ends: set[str] = set()
    for tag in ("NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
                "RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "RevenueFromContractWithCustomerIncludingAssessedTax"):
        ends.update(annual_facts(facts, tag, FLOW)["end"].tolist())
    return sorted(ends)[-n_years:]


def spread_company(ticker: str, facts: dict, n_years: int = 5) -> pd.DataFrame:
    """Long table: one row per (fiscal year end, field) with value and audit trail."""
    ends = fiscal_year_ends(facts, n_years)
    out = []
    for f in FIELDS:
        candidates = [annual_facts(facts, t, f.kind) for t in f.tags]
        for end in ends:
            for df in candidates:
                hit = df[df["end"] == end]
                if not hit.empty:
                    r = hit.iloc[0]
                    out.append({"ticker": ticker, "fy_end": end, "field": f.name, "value": f.sign * r["val"],
                                "source_tag": r["tag"], "accession": r["accn"], "filed": r["filed"]})
                    break
    # Lease discount rate is a percentage, not USD
    rate = annual_facts(facts, LEASE_RATE_TAG, STOCK, unit="pure")
    for end in ends:
        hit = rate[rate["end"] == end]
        if not hit.empty:
            r = hit.iloc[0]
            val = r["val"] * 100 if r["val"] < 1 else r["val"]  # some filers tag 0.045, others 4.5
            out.append({"ticker": ticker, "fy_end": end, "field": "lease_rate_pct", "value": val,
                        "source_tag": LEASE_RATE_TAG, "accession": r["accn"], "filed": r["filed"]})
    return pd.DataFrame(out)


DEBT_FIELDS = tuple(f for f in FIELDS if f.name in (
    "debt_combined", "debt_and_leases_total", "lt_debt_incl_current", "lt_debt_noncurrent",
    "debt_current", "lt_debt_current", "short_term_borrowings"))


def latest_quarter_debt_inputs(facts: dict, after: str) -> tuple[str | None, dict, str | None]:
    """Debt building blocks from the most recent 10-Q balance sheet dated after `after`.

    Annual reviews only see the 10-K. This reads the quarterly filings so a
    jump in borrowing between annual reviews is caught (see monitor.py).
    """
    gaap = facts.get("facts", {}).get("us-gaap", {})

    def q_rows(tag: str) -> list[dict]:
        rows = gaap.get(tag, {}).get("units", {}).get("USD", [])
        return [r for r in rows if r.get("form") == "10-Q" and "start" not in r and r["end"] > after]

    # 1) the latest quarter-end that has any debt fact
    ends = [r["end"] for f in DEBT_FIELDS for t in f.tags for r in q_rows(t)]
    if not ends:
        return None, {}, None
    q_end = max(ends)
    # 2) every debt building block at that quarter-end (latest filing wins)
    values, accn = {}, None
    for f in DEBT_FIELDS:
        for tag in f.tags:
            rows = [r for r in q_rows(tag) if r["end"] == q_end]
            if rows:
                r = max(rows, key=lambda x: x["filed"])
                values[f.name], accn = float(r["val"]), r["accn"]
                break
    return q_end, values, accn


def wide(spread_long: pd.DataFrame) -> pd.DataFrame:
    """One row per company-year, one column per field."""
    w = spread_long.pivot_table(index=["ticker", "fy_end"], columns="field", values="value", aggfunc="first")
    return w.reset_index()
