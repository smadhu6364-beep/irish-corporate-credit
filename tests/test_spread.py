"""Spreading: picking the right number out of thousands of XBRL facts."""
from src.credit import spread
from src.credit.spread import FLOW, STOCK


def test_annual_flow_ignores_quarters_and_10q(testco):
    rev = spread.annual_facts(testco, "RevenueFromContractWithCustomerExcludingAssessedTax", FLOW)
    # three fiscal years, no 3-month or 10-Q values
    assert rev["end"].tolist() == ["2023-12-31", "2024-12-31", "2025-12-31"]
    assert rev.set_index("end").loc["2025-12-31", "val"] == 1200e6


def test_restated_value_latest_filing_wins(testco):
    rev = spread.annual_facts(testco, "RevenueFromContractWithCustomerExcludingAssessedTax", FLOW).set_index("end")
    assert rev.loc["2024-12-31", "val"] == 1105e6
    assert rev.loc["2024-12-31", "accn"] == "0000000001-26-000001"


def test_stock_ignores_10q_and_durations(testco):
    debt = spread.annual_facts(testco, "LongTermDebtNoncurrent", STOCK)
    assert "2026-03-31" not in debt["end"].tolist()
    # a flow tag asked for as a stock returns nothing (it has start dates)
    assert spread.annual_facts(testco, "OperatingIncomeLoss", STOCK).empty


def test_fiscal_year_ends(testco):
    assert spread.fiscal_year_ends(testco) == ["2023-12-31", "2024-12-31", "2025-12-31"]


def test_every_value_has_an_audit_trail(pipeline):
    long = pipeline["long"]
    assert long[["source_tag", "accession", "filed"]].notna().all().all()


def test_lease_rate_converted_to_percent(pipeline):
    w = pipeline["wide"].set_index("fy_end")
    assert w.loc["2025-12-31", "lease_rate_pct"] == 5.0


def test_latest_quarter_debt_inputs(testco):
    q_end, values, accn = spread.latest_quarter_debt_inputs(testco, after="2025-12-31")
    assert q_end == "2026-03-31"
    assert values == {"lt_debt_noncurrent": 1100e6, "lt_debt_current": 50e6}
    assert accn == "0000000001-26-000009"


def test_no_quarter_after_year_end(testco):
    assert spread.latest_quarter_debt_inputs(testco, after="2026-06-30") == (None, {}, None)
