"""Test fixture: a small, made-up company ("TestCo") in SEC companyfacts format.

The tests never touch the network. TestCo's numbers are chosen so every
expected ratio can be worked out by hand (the arithmetic is in the tests),
and the fixture includes the traps real filings contain:

* a 3-month figure filed inside a 10-K (must be ignored for annual spreads)
* a 10-Q figure for the same tag (must be ignored for annual spreads)
* a restated prior-year figure in a later 10-K (latest filing must win)
* a 10-Q filed after the year end with much higher debt (the monitor must catch it)
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

M = 1_000_000
FY = {"2023": ("2023-01-01", "2023-12-31", "2024-02-15", "0000000001-24-000001"),
      "2024": ("2024-01-01", "2024-12-31", "2025-02-15", "0000000001-25-000001"),
      "2025": ("2025-01-01", "2025-12-31", "2026-02-15", "0000000001-26-000001")}


def _flow(vals: dict[str, float]) -> list[dict]:
    return [{"start": FY[y][0], "end": FY[y][1], "val": v * M, "form": "10-K", "filed": FY[y][2], "accn": FY[y][3]}
            for y, v in vals.items()]


def _stock(vals: dict[str, float]) -> list[dict]:
    return [{"end": FY[y][1], "val": v * M, "form": "10-K", "filed": FY[y][2], "accn": FY[y][3]}
            for y, v in vals.items()]


def _same(v: float) -> dict[str, float]:
    return {"2023": v, "2024": v, "2025": v}


def build_testco() -> dict:
    usd = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": _flow({"2023": 1000, "2024": 1100, "2025": 1200}) + [
            # trap 1: a fourth-quarter (3-month) figure inside the 10-K
            {"start": "2025-10-01", "end": "2025-12-31", "val": 320 * M, "form": "10-K", "filed": "2026-02-15",
             "accn": FY["2025"][3]},
            # trap 2: a 10-Q figure
            {"start": "2025-01-01", "end": "2025-09-30", "val": 880 * M, "form": "10-Q", "filed": "2025-11-01",
             "accn": "0000000001-25-000009"},
            # trap 3: FY2024 restated in the FY2025 10-K -> 1,105 must win over 1,100
            {"start": "2024-01-01", "end": "2024-12-31", "val": 1105 * M, "form": "10-K", "filed": "2026-02-15",
             "accn": FY["2025"][3]},
        ],
        "OperatingIncomeLoss": _flow({"2023": 200, "2024": 220, "2025": 150}),
        "DepreciationDepletionAndAmortization": _flow(_same(50)),
        "GoodwillImpairmentLoss": _flow({"2025": 100}),
        "InterestExpense": _flow(_same(30)),
        "InterestPaidNet": _flow(_same(28)),
        "IncomeTaxesPaidNet": _flow(_same(40)),
        "NetCashProvidedByUsedInOperatingActivities": _flow({"2023": 220, "2024": 240, "2025": 200}),
        "PaymentsToAcquirePropertyPlantAndEquipment": _flow(_same(60)),
        "PaymentsOfDividendsCommonStock": _flow(_same(50)),
        "OperatingLeaseCost": _flow(_same(20)),
        "OperatingLeaseLiability": _stock(_same(80)),
        "CashAndCashEquivalentsAtCarryingValue": _stock(_same(100)),
        "Assets": _stock(_same(2000)),
        "LongTermDebtNoncurrent": _stock({"2023": 500, "2024": 500, "2025": 700}) + [
            # trap 4: 10-Q after the year end - borrowing jumps (an acquisition, say)
            {"end": "2026-03-31", "val": 1100 * M, "form": "10-Q", "filed": "2026-05-01", "accn": "0000000001-26-000009"}],
        "LongTermDebtCurrent": _stock(_same(50)) + [
            {"end": "2026-03-31", "val": 50 * M, "form": "10-Q", "filed": "2026-05-01", "accn": "0000000001-26-000009"}],
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": _stock(_same(800)),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths": _stock({"2025": 50}),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo": _stock({"2025": 100}),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree": _stock({"2025": 100}),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour": _stock({"2025": 100}),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive": _stock({"2025": 100}),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive": _stock({"2025": 300}),
    }
    gaap = {tag: {"units": {"USD": rows}} for tag, rows in usd.items()}
    gaap["OperatingLeaseWeightedAverageDiscountRatePercent"] = {"units": {"pure": [
        {"end": FY[y][1], "val": 0.05, "form": "10-K", "filed": FY[y][2], "accn": FY[y][3]} for y in FY]}}
    return {"cik": 1, "entityName": "TestCo plc", "facts": {"us-gaap": gaap}}


@pytest.fixture
def testco() -> dict:
    return build_testco()


@pytest.fixture
def pipeline(testco):
    """Run every stage on TestCo and hand back the intermediate tables."""
    from src.credit import metrics, monitor, quality, scorecard, spread, stress

    long = spread.spread_company("TST", testco)
    w = spread.wide(long)
    m = metrics.compute(w)
    s = scorecard.score(m)
    st = stress.run(m, w)
    return {"long": long, "wide": w, "metrics": m, "score": s, "stress": st,
            "flags": monitor.annual_flags(m, st),
            "quarter": monitor.quarter_monitor({"TST": testco}, m),
            "dq": quality.run(w, m)}
