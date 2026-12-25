"""Financial risk bands, downside case, warnings, monitor, data quality and memo wording."""
import re

import numpy as np
import pandas as pd
import pytest

from src.credit import memo
from src.credit.monitor import annual_flags
from src.credit.scorecard import debt_ebitda_category, ffo_debt_category


# --- S&P standard-volatility band edges ------------------------------------
@pytest.mark.parametrize("ffo,cat", [(61, 1), (60, 2), (45.01, 2), (45, 3), (30, 4), (20.5, 4), (12, 6), (-5, 6)])
def test_ffo_debt_bands(ffo, cat):
    assert ffo_debt_category(ffo) == cat


@pytest.mark.parametrize("lev,cat", [(1.49, 1), (1.5, 2), (2.99, 3), (3.0, 4), (4.99, 5), (5.0, 6), (-1.0, 6)])
def test_debt_ebitda_bands(lev, cat):
    assert debt_ebitda_category(lev) == cat


def test_missing_ratio_is_not_scored():
    assert np.isnan(ffo_debt_category(np.nan)) and np.isnan(debt_ebitda_category(np.nan))


def test_score_uses_three_year_averages_and_weaker_ratio(pipeline):
    s = pipeline["score"].iloc[0]
    # leverage 2023: 630/270, 2024: 630/290, 2025: 830/320
    assert s["debt_to_ebitda_3y"] == pytest.approx((630 / 270 + 630 / 290 + 830 / 320) / 3)
    # FFO 198, 218, 248 over adjusted debt 630, 630, 830
    assert s["ffo_to_debt_3y"] == pytest.approx((198 / 630 + 218 / 630 + 248 / 830) / 3 * 100)
    assert s["cat_debt_ebitda"] == 3 and s["cat_ffo_debt"] == 3
    assert s["financial_risk_profile"] == "intermediate"


# --- downside case --------------------------------------------------------
def test_stress_case(pipeline):
    st = pipeline["stress"].iloc[0]
    # EBITDA 320 -> 256; debt due in 24 months 50 + 100 = 150 refinanced at +200bp -> +3 interest
    assert st["stress_debt_to_ebitda"] == pytest.approx(830 / 256)
    assert st["stress_ffo_to_debt"] == pytest.approx((248 - 64 - 3) / 830 * 100)
    assert st["stress_ebitda_cover"] == pytest.approx(256 / 37)
    # headroom: net debt 730 hits 3.5x when EBITDA = 208.6 -> a 34.8% fall
    assert st["ebitda_drop_to_3_5x_net_pct"] == pytest.approx((1 - 730 / 1120) * 100)
    assert st["debt_capacity_at_3x"] == pytest.approx(130e6)
    # sources: cash 100 + FOCF 140 against 150 due
    assert st["sources_to_24m_maturities"] == pytest.approx(240 / 150)
    assert (st["base_profile"], st["stress_profile"], st["notches_down"]) == ("significant", "significant", 0)


# --- early warnings ---------------------------------------------------------
def test_no_flags_for_testco(pipeline):
    assert pipeline["flags"].iloc[0]["n_flags"] == 0


def test_flags_fire_and_respect_materiality(pipeline):
    m = pipeline["metrics"].copy()
    i = m.index[m["fy_end"] == "2025-12-31"][0]
    m.loc[i, ["debt_to_ebitda", "ffo_to_debt", "ebitda_interest_cover", "focf", "equity"]] = [3.5, 15.0, 3.0, -10.0, -1.0]
    flags = annual_flags(m, pipeline["stress"]).iloc[0]["flags"]
    for text in ("leverage up", "FFO/debt down", "interest cover low", "negative free operating cash flow", "negative equity"):
        assert text in flags
    # a big fall in FFO/debt that stays in the top band (above 60%) is not a warning
    m.loc[i, ["debt_to_ebitda", "ffo_to_debt", "ebitda_interest_cover", "focf", "equity"]] = [2.2, 300.0, 9.0, 10.0, 1.0]
    m.loc[m["fy_end"] == "2024-12-31", "ffo_to_debt"] = 500.0
    assert "FFO/debt" not in annual_flags(m, pipeline["stress"]).iloc[0]["flags"]


# --- 10-Q monitor -------------------------------------------------------------
def test_quarter_monitor_catches_new_borrowing(pipeline):
    q = pipeline["quarter"].iloc[0]
    assert q["quarter_end"] == "2026-03-31"
    assert q["quarter_debt"] == pytest.approx(1150e6)
    assert q["change_pct"] == pytest.approx((1150 / 750 - 1) * 100)
    assert bool(q["material_change"]) is True


# --- data quality -------------------------------------------------------------
def test_data_quality_passes_on_clean_data(pipeline):
    dq = pipeline["dq"]
    # only 3 fiscal years in the fixture, so the history check must warn (needs 4); all else passes
    assert dq[dq["check"] == "years_available"].iloc[0]["status"] == "warn"
    assert (dq[dq["check"] != "years_available"]["status"] != "warn").all()
    sched = dq[(dq["check"] == "debt_vs_schedule") & (dq["fy_end"] == "2025-12-31")].iloc[0]
    assert sched["status"] == "pass"  # 750 term debt = 50+100+100+100+100+300


# --- memo wording ----------------------------------------------------------------
@pytest.mark.parametrize("x,text", [(-39.0, "already above 3.5x"), (0.0, "already above 3.5x"),
                                    (34.8, "35%"), (130.0, "net cash"), (np.nan, "n/a")])
def test_headroom_wording(x, text):
    assert memo._headroom(x) == text


@pytest.mark.parametrize("chg,annual,quarter,text", [
    (np.inf, 0.0, 1512e6, "new debt 1,512m"), (np.nan, 750e6, np.nan, "no 10-Q yet"),
    (-0.3, 100.0, 99.7, "0%"), (103.2, 9895e6, 20106e6, "+103%"), (-9.4, 100.0, 90.6, "-9%")])
def test_debt_change_wording(chg, annual, quarter, text):
    assert memo._debt_change(chg, annual, quarter) == text


def test_recommendation_rules(pipeline):
    score, stress = pipeline["score"].iloc[0], pipeline["stress"].iloc[0]
    q = pipeline["quarter"].iloc[0]
    rec, reasons = memo.recommendation(score, stress, 0, q)
    assert rec.startswith("CAUTIOUS") and any("borrowing changed materially" in r for r in reasons)
    rec, _ = memo.recommendation(score, stress, 0, None)
    assert rec == "SUPPORTIVE"
    rec, _ = memo.recommendation(score, stress, 1, None)
    assert rec == "SUPPORTIVE WITH CONDITIONS"


def test_memo_renders(pipeline, testco):
    tk = "TST"
    text = memo.company_memo(tk, {"name": "TestCo plc", "cik": 1, "sic_description": "Test"}, pipeline["metrics"],
                             pipeline["score"].iloc[0], pipeline["stress"].iloc[0], pipeline["flags"].iloc[0],
                             pipeline["quarter"].iloc[0], pipeline["long"])
    assert "## Recommendation: CAUTIOUS" in text
    assert "0000000001-26-000001" in text  # data trail cites the filing
    assert not re.search(r"\bnan\b", text, re.I)


def test_memo_without_10q_says_so(pipeline):
    q = pipeline["quarter"].iloc[0].copy()
    q[["quarter_end", "accession"]] = np.nan  # how pandas stores "no 10-Q yet"
    q["quarter_debt"], q["change_pct"], q["material_change"] = np.nan, np.nan, False
    text = memo.company_memo("TST", {"name": "TestCo plc", "cik": 1, "sic_description": "Test"}, pipeline["metrics"],
                             pipeline["score"].iloc[0], pipeline["stress"].iloc[0], pipeline["flags"].iloc[0],
                             q, pipeline["long"])
    assert "No 10-Q filed since the last 10-K." in text
    assert not re.search(r"\bnan\b", text, re.I)


def test_pro_forma_leverage(pipeline):
    last = pipeline["metrics"].set_index("fy_end").loc["2025-12-31"]
    # 10-Q debt 1,150 + lease liability 80, over annual adjusted EBITDA 320
    assert memo.pro_forma_leverage(1150e6, last) == pytest.approx(1230 / 320)
