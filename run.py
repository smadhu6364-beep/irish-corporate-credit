"""Run the whole credit pipeline.

    python run.py            # use cached SEC data (downloads anything missing)
    python run.py --refresh  # re-download every filing first

Steps: verify Irish incorporation -> spread -> adjust and compute ratios ->
financial risk profile -> downside case -> early warnings + 10-Q monitor ->
data-quality checks -> peer ranking in DuckDB -> charts -> memos.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import duckdb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from src.credit import memo, metrics, monitor, quality, scorecard, sec, spread, stress  # noqa: E402
from src.credit.universe import UNIVERSE  # noqa: E402

ROOT = Path(__file__).resolve().parent
PROC, OUT = ROOT / "data" / "processed", ROOT / "outputs"


def peer_ranking(latest: pd.DataFrame) -> pd.DataFrame:
    """Percentile rank of each company against the peer group, in SQL (DuckDB)."""
    con = duckdb.connect()
    con.register("m", latest)
    sql = (ROOT / "sql" / "peer_ranking.sql").read_text()
    return con.execute(sql).df()


def charts(scores: pd.DataFrame, stress_df: pd.DataFrame) -> None:
    (OUT / "charts").mkdir(parents=True, exist_ok=True)
    # 1. Leverage map with the S&P debt/EBITDA bands
    fig, ax = plt.subplots(figsize=(9, 6))
    d = scores.dropna(subset=["debt_to_ebitda_3y", "ffo_to_debt_3y"])
    d = d[d["debt_to_ebitda_3y"] > 0]
    y_cap = 150  # very low-debt names have huge FFO/debt: pin them to the top edge, labelled, never dropped
    bands = [(0, 1.5, "minimal"), (1.5, 2, "modest"), (2, 3, "intermediate"), (3, 4, "significant"),
             (4, 5, "aggressive"), (5, 7, "highly leveraged")]
    for i, (lo, hi, name) in enumerate(bands):
        ax.axvspan(lo, hi, color=plt.cm.RdYlGn_r(i / 5), alpha=0.15, lw=0)
        ax.text((lo + hi) / 2, y_cap * 0.985, name, ha="center", va="top", fontsize=7.5, color="#444")
    # hand-placed label offsets (points) where companies sit close together
    offsets = {"ALKS": (-6, -16), "ACN": (6, 2), "STE": (-24, 3), "ETN": (5, 6), "LIN": (6, 0), "PNR": (5, -11), "JCI": (-10, 7), "MDT": (5, -3),
               "ADNT": (-12, -12), "SW": (5, 3), "AON": (5, -8), "JAZZ": (-30, -2), "FLUT": (5, -8)}
    for _, r in d.iterrows():
        x, y = r["debt_to_ebitda_3y"], r["ffo_to_debt_3y"]
        capped = y > y_cap
        ax.scatter(x, min(y, y_cap * 0.93), color="#1f3b73", marker="^" if capped else "o", zorder=3)
        label = f"{r['ticker']} ({y:.0f}%, off scale)" if capped else r["ticker"]
        ax.annotate(label, (x, min(y, y_cap * 0.93)), xytext=offsets.get(r["ticker"], (4, 3)),
                    textcoords="offset points", fontsize=8)
    ax.set_ylim(0, y_cap)
    ax.set_xlim(0, 7)
    ax.set_xlabel("Adjusted debt / EBITDA, 3-year average (x)")
    ax.set_ylabel("FFO / adjusted debt, 3-year average (%)")
    ax.set_title("Irish-incorporated SEC filers: leverage vs cash flow cover (S&P bands)")
    fig.tight_layout()
    fig.savefig(OUT / "charts" / "leverage_map.png", dpi=150)
    plt.close(fig)

    # 2. Maturity walls for the 10 largest borrowers
    cols = ["maturity_y1", "maturity_y2", "maturity_y3", "maturity_y4", "maturity_y5", "maturity_after_y5"]
    top = stress_df.assign(total=stress_df[cols].sum(axis=1)).nlargest(10, "total").set_index("ticker")[cols] / 1e9
    fig, ax = plt.subplots(figsize=(10, 5))
    top.plot(kind="bar", stacked=True, ax=ax, colormap="viridis")
    ax.set_ylabel("USD bn")
    ax.set_title("Debt maturity walls (principal due by year, latest 10-K)")
    ax.legend(["Year 1", "Year 2", "Year 3", "Year 4", "Year 5", "After 5"], fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "charts" / "maturity_walls.png", dpi=150)
    plt.close(fig)


def main(refresh: bool = False) -> None:
    # Download (or load cache) - kept outside the timed section
    profiles, facts = {}, {}
    for tk, cik in UNIVERSE.items():
        p = sec.profile(cik, refresh)
        if not p["irish_incorporated"]:
            print(f"skip {tk}: not incorporated in Ireland per SEC records")
            continue
        profiles[tk], facts[tk] = p, sec.company_facts(cik, refresh)

    t0 = time.perf_counter()
    spread_long = pd.concat([spread.spread_company(tk, f) for tk, f in facts.items()], ignore_index=True)
    wide = spread.wide(spread_long)
    m = metrics.compute(wide)
    scores = scorecard.score(m)
    st = stress.run(m, wide)
    flags = monitor.annual_flags(m, st)
    quarter = monitor.quarter_monitor(facts, m)
    dq = quality.run(wide, m)
    latest = m.sort_values("fy_end").groupby("ticker").tail(1).reset_index(drop=True)
    peers = peer_ranking(latest)

    recs, memos = {}, {}
    for tk in profiles:
        s_row = scores.set_index("ticker").loc[tk]
        x_row = st.set_index("ticker").loc[tk]
        f_row = flags.set_index("ticker").loc[tk] if tk in set(flags["ticker"]) else None
        q_row = quarter.set_index("ticker").loc[tk] if tk in set(quarter["ticker"]) else None
        rec, _ = memo.recommendation(s_row, x_row, int(f_row["n_flags"]) if f_row is not None else 0, q_row)
        recs[tk] = rec.split(" - ")[0]
        memos[tk] = memo.company_memo(tk, profiles[tk], m, s_row, x_row, f_row, q_row, spread_long)
    runtime = time.perf_counter() - t0

    # Write outputs
    PROC.mkdir(parents=True, exist_ok=True)
    (OUT / "memos").mkdir(parents=True, exist_ok=True)
    spread_long.to_csv(PROC / "spread_long.csv", index=False)
    pd.DataFrame(profiles.values()).to_csv(PROC / "companies.csv", index=False)
    m.round(4).to_csv(OUT / "metrics.csv", index=False)
    scores.round(3).to_csv(OUT / "scorecard.csv", index=False)
    st.round(3).to_csv(OUT / "stress_test.csv", index=False)
    flags.to_csv(OUT / "early_warnings.csv", index=False)
    quarter.round(2).to_csv(OUT / "quarter_monitor.csv", index=False)
    dq.to_csv(OUT / "data_quality.csv", index=False)
    peers.round(3).to_csv(OUT / "peer_ranking.csv", index=False)
    for tk, text in memos.items():
        (OUT / "memos" / f"{tk}.md").write_text(text, encoding="utf-8")
    (OUT / "PORTFOLIO_SUMMARY.md").write_text(
        memo.portfolio_summary(scores, st, flags, quarter, recs, profiles, runtime, len(spread_long), m), encoding="utf-8")
    charts(scores, st)

    warn = (dq["status"] == "warn").sum()
    print(f"{len(profiles)} companies, {len(spread_long):,} spread values, {len(m)} company-years")
    print(f"pipeline (spread -> memos) ran in {runtime:.2f}s; data-quality warnings: {warn} of {len(dq)} checks")
    print(pd.Series(recs).value_counts().to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-download all SEC data")
    main(ap.parse_args().refresh)
