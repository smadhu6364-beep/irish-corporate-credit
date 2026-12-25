"""Adjusted metrics. Expected values are worked out by hand in the comments."""
import numpy as np
import pandas as pd
import pytest

from src.credit.metrics import build_debt, compute


def latest(pipeline) -> pd.Series:
    return pipeline["metrics"].set_index("fy_end").loc["2025-12-31"]


def test_adjusted_ebitda(pipeline):
    m = latest(pipeline)
    # EBIT 150 + D&A 50 + goodwill impairment 100 + operating lease cost 20
    assert m["adj_ebitda"] == pytest.approx(320e6)
    assert m["impairment_addback"] == pytest.approx(100e6)


def test_adjusted_debt_and_leverage(pipeline):
    m = latest(pipeline)
    # debt 700 + 50 current, plus 80 operating lease liability
    assert m["reported_debt"] == pytest.approx(750e6)
    assert m["adj_debt"] == pytest.approx(830e6)
    assert m["debt_to_ebitda"] == pytest.approx(830 / 320)
    assert m["net_debt_to_ebitda"] == pytest.approx(730 / 320)


def test_interest_and_ffo(pipeline):
    m = latest(pipeline)
    # lease interest = 80 x 5% = 4; interest = 30 + 4
    assert m["lease_interest"] == pytest.approx(4e6)
    assert m["interest"] == pytest.approx(34e6)
    # FFO = 320 - cash interest 28 - lease interest 4 - cash taxes 40
    assert m["ffo"] == pytest.approx(248e6)
    assert m["ffo_to_debt"] == pytest.approx(248 / 830 * 100)
    assert m["ffo_method"] == "cash interest / cash taxes"


def test_cash_flow_measures(pipeline):
    m = latest(pipeline)
    assert m["focf"] == pytest.approx(140e6)  # 200 - 60
    assert m["dcf"] == pytest.approx(90e6)    # 140 - dividends 50


def test_debt_hierarchy_prefers_combined_tag():
    row = {"debt_combined": 900.0, "lt_debt_noncurrent": 500.0, "lt_debt_current": 50.0}
    assert build_debt(row) == (900.0, "DebtLongtermAndShorttermCombinedAmount")


def test_debt_hierarchy_total_incl_leases():
    assert build_debt({"debt_and_leases_total": 640.0})[0] == 640.0


def test_debt_hierarchy_lt_incl_current_adds_short_term():
    debt, method = build_debt({"lt_debt_incl_current": 600.0, "short_term_borrowings": 40.0})
    assert debt == 640.0 and "short-term" in method


def test_debt_hierarchy_pieces():
    assert build_debt({"lt_debt_noncurrent": 500.0, "debt_current": 70.0})[0] == 570.0
    assert build_debt({"lt_debt_noncurrent": 500.0, "lt_debt_current": 50.0, "short_term_borrowings": 20.0})[0] == 570.0


def test_debt_hierarchy_debt_free():
    debt, method = build_debt({})
    assert debt == 0.0 and "debt-free" in method


def _one_row(**kw) -> pd.DataFrame:
    base = {"ticker": "X", "fy_end": "2025-12-31", "revenue": 1000.0, "operating_income": 100.0,
            "cfo": 100.0, "lt_debt_noncurrent": 300.0, "total_assets": 2000.0}
    base.update(kw)
    return pd.DataFrame([base])


def test_da_total_tag_used_when_complete():
    m = compute(_one_row(da_total=80.0, depreciation=50.0, amortization=30.0)).iloc[0]
    assert m["da"] == 80.0 and m["da_method"] == "total D&A tag"


def test_da_parts_used_when_total_tag_is_incomplete():
    # the Jazz case: the "total" tag held depreciation only
    m = compute(_one_row(da_total=42.0, depreciation=42.0, amortization=655.0)).iloc[0]
    assert m["da"] == 697.0
    assert "smaller than the parts" in m["da_method"]


def test_overlapping_impairment_tags_not_double_counted():
    m = compute(_one_row(impairment_asset=60.0, impairment_goodwill=40.0, impairment_intangible=30.0)).iloc[0]
    assert m["impairment_addback"] == 70.0  # max(60, 40 + 30), not 130


def test_acquired_iprd_added_back():
    m = compute(_one_row(acquired_iprd=948.0, operating_income=-430.0, da_total=696.0)).iloc[0]
    assert m["iprd_addback"] == 948.0
    assert m["adj_ebitda"] == pytest.approx(-430 + 696 + 948)


def test_missing_lease_rate_is_flagged():
    m = compute(_one_row(op_lease_liability=100.0, operating_lease_cost=20.0)).iloc[0]
    assert m["lease_interest"] == pytest.approx(5.0)
    assert "lease rate assumed 5%" in m["lease_method"]


def test_debt_free_company_has_infinite_ffo_to_debt():
    m = compute(_one_row(lt_debt_noncurrent=np.nan)).iloc[0]
    assert m["adj_debt"] == 0.0 and np.isinf(m["ffo_to_debt"])


def test_year_without_balance_sheet_is_blank_not_debt_free():
    # earliest year of a 10-K: income statement and cash flow, but no balance sheet
    m = compute(_one_row(lt_debt_noncurrent=np.nan, cash=50.0, total_assets=np.nan)).iloc[0]
    assert np.isnan(m["adj_debt"]) and np.isnan(m["debt_to_ebitda"]) and np.isnan(m["ffo_to_debt"])
    assert "no balance sheet" in m["debt_method"]
    # with a balance sheet and no debt tags, the company really is debt-free
    m = compute(_one_row(lt_debt_noncurrent=np.nan, total_assets=900.0)).iloc[0]
    assert m["adj_debt"] == 0.0
