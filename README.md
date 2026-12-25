# Irish corporate credit monitor

![tests](https://github.com/smadhu6364-beep/irish-corporate-credit/actions/workflows/tests.yml/badge.svg)

A corporate credit analysis pipeline built on free SEC data. It covers the 20 largest non-financial companies that are **incorporated in Ireland** and file with the US SEC (Medtronic, Accenture, CRH, Eaton, Linde, Aon, Flutter and others). For each company it:

1. spreads 5 years of financial statements straight from XBRL filings, with every number traced to its filing,
2. makes rating-agency style adjustments (leases, impairments, acquired R&D),
3. scores the financial risk profile on S&P's published bands,
4. runs a downside case, debt-capacity and maturity-wall test,
5. raises early warnings, including **debt changes in 10-Q filings since the last annual report**,
6. writes a credit memo with a rule-based recommendation and questions for a credit committee.

It processes all 20 companies in about 5 seconds from cached filings. There are 60 tests and CI.

> Built as a learning project for corporate banking credit analysis. It is not investment advice and not a credit rating.

## Results (run of 25 Dec 2026)

| | |
|---|---|
| Companies | 20 (incorporation checked against each company's SEC record or 10-K cover page) |
| Spread values | 3,321, each with XBRL tag, accession number and filing date |
| Company-years | 98 |
| Data-quality checks | 295 run, 0 warnings |
| Pipeline run time | 4–6 s for all 20 (spread → memos), from cached filings |
| Recommendations | CAUTIOUS 10, SUPPORTIVE 7, SUPPORTIVE WITH CONDITIONS 3 |

![Leverage map](outputs/charts/leverage_map.png)

**The 10-Q monitor found four companies whose debt rose sharply after their last annual report.** A review based on the 10-K alone would understate their current leverage:

| Company | Debt at last 10-K | Debt at 30 Sep 2026 10-Q | Debt/EBITDA at year-end | Pro-forma with 10-Q debt |
|---|---|---|---|---|
| Alkermes | $0m | $1,512m | 0.2x | 5.2x |
| Eaton | $9,895m | $20,106m | 1.7x | 3.2x |
| Aon | $15,249m | $28,041m | 3.4x | 6.1x |
| nVent | $1,560m | $2,181m | 2.0x | 2.7x |

The pro-forma figure uses the last annual EBITDA, before any EBITDA that the new money buys. Each memo therefore asks the committee what the borrowing was for. The debt figures were checked by hand against the tags in each 10-Q.

The full ranking is in [outputs/PORTFOLIO_SUMMARY.md](outputs/PORTFOLIO_SUMMARY.md). One memo per company is in [outputs/memos/](outputs/memos/); [Eaton](outputs/memos/ETN.md) is a good one to start with.

![Maturity walls](outputs/charts/maturity_walls.png)

## What this adds to a once-a-year manual review

A typical bank process spreads a borrower's statements by hand at the annual review, then looks again a year later. This project does not replace analyst judgement, and it is not a claim about any particular bank's internal systems. It shows four things that can be done better with public data and a small amount of code:

| Manual annual review | This pipeline |
|---|---|
| Spreading takes hours per company | 20 companies in about 5 seconds once filings are cached |
| Numbers keyed in by hand can't easily be traced | Every input carries its XBRL tag and SEC accession number ([spread_long.csv](data/processed/spread_long.csv)) |
| New borrowing is seen at the next annual review | 10-Q balance sheets are checked against the last 10-K; a rise of 25% or more is flagged with pro-forma leverage (4 caught in this run) |
| Checks depend on the reviewer | 295 automated data-quality checks; 60 unit tests pin the method |
| Judgement on recommendations varies | Recommendation rules are printed in every memo, so they can be challenged and changed |

A GitHub Actions job ([monitor.yml](.github/workflows/monitor.yml)) re-downloads the filings every Monday and posts the portfolio summary to the run page. Between reviews, the portfolio is therefore watched every week, not once a year.

## How it works (read this to learn the method)

```
SEC EDGAR (free, no key)
  └─ sec.py         download + cache: company profile, all XBRL facts, 10-K cover page
       └─ spread.py     pick the right fact for each line item and year (the "spread")
            └─ metrics.py   rating-agency adjustments and ratios
                 ├─ scorecard.py  S&P financial risk profile (3-year averages)
                 ├─ stress.py     downside case, headroom, debt capacity, maturity wall
                 ├─ monitor.py    early-warning flags + 10-Q debt monitor
                 ├─ quality.py    data-quality checks
                 ├─ sql/peer_ranking.sql  peer percentile ranks in DuckDB
                 └─ memo.py       credit memo per company + portfolio summary
```

### 1. Getting the data: `sec.py`
SEC publishes every number from every filing as XBRL "company facts" JSON at `data.sec.gov`. It is free and needs no API key, only a descriptive User-Agent header (set `SEC_USER_AGENT`). Files are cached in `data/raw/` so reruns are instant and SEC servers aren't hit twice.

**Irish incorporation is checked, not assumed.** The SEC profile's `stateOfIncorporation` should be `L2` (Ireland). Five companies leave it blank, so the code opens their latest 10-K and reads the `dei:EntityIncorporationStateCountryCode` tag from the cover page. All 20 were confirmed.

### 2. Spreading: `spread.py`
A company may report the same concept under different tags, and the facts file holds quarterly, annual and restated values side by side. The rules:
- Each line item has an ordered list of fallback tags. For example, revenue is `RevenueFromContractWithCustomerExcludingAssessedTax`, then `Revenues`, and so on.
- Only 10-K values are used. A flow (revenue, cash flow) must cover 340–380 days, so quarters filed inside a 10-K are ignored. A stock (debt, cash) must be a point in time.
- When a year was restated, the **latest filing wins**.
- Every value keeps its tag, accession number and filing date.

### 3. Adjustments and ratios: `metrics.py`
Reported numbers aren't comparable across companies. One leases its offices and another owns them; one books a large write-off in a bad year. Agencies adjust for this. The main S&P conventions that can be computed from XBRL are:

| Item | Definition |
|---|---|
| Adjusted debt | reported borrowings (incl. finance leases) + operating lease liabilities |
| Adjusted EBITDA | EBIT + D&A + non-cash impairments + acquired in-process R&D written off + operating lease cost |
| Interest | interest expense + lease interest (lease liability × weighted-average lease discount rate) |
| FFO (funds from operations) | adjusted EBITDA − cash interest − lease interest − cash taxes |

Real filings forced several rules. Each one is covered by a test:
- **Debt hierarchy.** The model uses one combined debt tag if it exists. Otherwise it uses the total including leases, then long-term debt including the current portion plus short-term borrowings, then the non-current plus current pieces.
- **D&A.** Jazz's "total D&A" tag held depreciation only ($42m against $655m of amortisation). When the total is smaller than its parts, the parts are used.
- **Impairments.** Overlapping tags are not double counted; the largest is taken.
- **Acquired R&D.** In 2025 Jazz expensed $948m for a drug programme bought as an asset acquisition. That is a one-off purchase price paid in investing cash flow, not a running cost, so it is added back (Jazz 2025 leverage 18.7x → 4.4x). The memo asks whether buying pipeline is a recurring strategy, because if it is, the add-back is wrong.
- **Missing balance sheet.** A 10-K has 3 years of income statement but only 2 years of balance sheet. The earliest year can show cash but no debt, which means "not reported", not "debt-free". These cells are left blank instead of shown as zero (CRH 2021, Flutter 2022, Smurfit Westrock 2022).

Every row has `*_method` columns that say how each number was built. For example: `debt = long-term incl. current + short-term borrowings`, or `lease rate assumed 5%`.

### 4. Financial risk profile: `scorecard.py`
This uses S&P's core ratio bands for standard-volatility industries, applied to **3-year averages**:

| Profile | FFO/debt (%) | Debt/EBITDA (x) |
|---|---|---|
| 1 minimal | > 60 | < 1.5 |
| 2 modest | 45–60 | 1.5–2 |
| 3 intermediate | 30–45 | 2–3 |
| 4 significant | 20–30 | 3–4 |
| 5 aggressive | 12–20 | 4–5 |
| 6 highly leveraged | < 12 | > 5 |

When the two ratios point to different profiles, the weaker one is used. This is the financial half of a rating only (see limits).

### 5. Downside case: `stress.py`
- **Shock:** EBITDA falls 20%, and debt maturing within 24 months is refinanced 200bp more expensively. The output shows where leverage, FFO/debt and interest cover land, and whether the profile drops.
- **Headroom:** how far EBITDA can fall before net leverage reaches 3.5x, a common maintenance-covenant level. The memo shows "already above 3.5x" or "net cash" where those apply.
- **Debt capacity:** how much more debt the company could carry at 3.0x.
- **Maturity wall:** cash plus positive free operating cash flow, compared with debt due in the next 24 months.

All of these are parameters of the `Scenario` dataclass and can be edited.

### 6. Early warnings: `monitor.py`
- **Annual flags with materiality, so the list isn't noise.** A flag fires when:
  - leverage rises by 0.5x or more
  - FFO/debt falls by 10 points or more and is below 60%
  - interest cover is below 4x, or has fallen 25% and is below 10x
  - free operating cash flow is negative
  - maturities are larger than sources
  - equity is negative
- **10-Q monitor:** finds the latest quarterly balance sheet after the 10-K, rebuilds debt with the same hierarchy, and flags a rise of 25% or more with pro-forma leverage.

### 7. Data quality: `quality.py`
- Debt is checked against the principal repayment schedule in the debt footnote (within 15%).
- The debt figure the model uses is checked against the balance-sheet pieces (within 5%).
- EBITDA margin must be plausible.
- At least 4 years must be available.

On the live data these checks surfaced false gaps (commercial paper counted against the term-debt schedule; a check reading a tag the model does not use), which were fixed. The final run has 0 warnings in 295 checks.

### 8. Peer ranking: `sql/peer_ranking.sql`
DuckDB runs `percent_rank()` window functions to show where each company sits against the other 19 on leverage, FFO/debt, FOCF/debt, interest cover and margin.

### 9. Memo: `memo.py`
The memo follows the usual order of a bank credit paper:
1. recommendation
2. snapshot
3. financial risk
4. cash flow and capital allocation
5. maturities
6. downside case
7. early warnings
8. committee questions
9. data trail with accession numbers

The recommendation rules are printed in every memo:
- **CAUTIOUS** if any of these apply: the profile is aggressive or worse, headroom is under 20%, debt changed materially after the 10-K, or there are 2 or more flags.
- **SUPPORTIVE WITH CONDITIONS** if the profile is significant, there is one flag, or the downside case drops the profile 2 or more categories.
- **SUPPORTIVE** otherwise.

## Limits (what a credit analyst would still do)

- **Business risk is not scored.** S&P combines financial risk with business risk (competitive position, industry risk, country risk). A company with a strong market position, such as Medtronic, can carry more leverage for the same rating. Medtronic and Aon look weaker here than their overall credit standing because only the financial half is measured.
- **Only the standard-volatility table is used.** S&P also publishes medial- and low-volatility tables with looser bands for more stable sectors.
- **Several items need footnote reading:** pension deficits, hybrid securities, guarantees, non-recourse debt and surplus-cash netting. None of these are adjusted.
- **Undrawn committed bank lines (revolvers) are not in XBRL.** Liquidity sources here are understated.
- **Lease assumptions.** Where a company doesn't tag lease cost, it is estimated at 25% of the lease liability (25 of 98 company-years). Where the lease discount rate is missing, 5% is assumed (14 company-years). Both are flagged in the method columns.
- **Partial tags.** Aon reports amortisation of intangibles under its own (non-US-GAAP) tag, which the SEC company-facts API does not include. Its D&A and EBITDA are therefore understated and its leverage overstated; it is flagged `partial` in the method column.
- **Some cross-checks are weak.** The debt consistency check only adds information where a company also reports a single total; where debt is built from the pieces, it agrees by construction.
- Annual EBITDA is used for the 10-Q pro-forma; a last-twelve-months EBITDA from quarterly data would be more precise.

## Future work

Tracked as [issues](https://github.com/smadhu6364-beep/irish-corporate-credit/issues) in two milestones (v1.1 quarterly monitoring, v2.0 analyst workflow).


- **LLM-drafted memo narrative (Claude API).** Pass the metric table and spread trail to a model that writes the narrative sections. Every number would be cited to its accession, and any number not in the table would be rejected, so the model drafts text and never invents figures.
- **Real-time triggers.** Use EDGAR's RSS feed to rerun one company the moment it files an 8-K, 10-Q or 10-K, instead of a weekly schedule.
- **Last-twelve-months spreads** built from 10-Qs, so ratios update every quarter and not only the debt.
- **IFRS filers** (Ryanair, ICON) via the `ifrs-full` taxonomy.
- **Covenant tracking:** read covenant definitions from credit agreements filed as exhibits, and test them each quarter.
- **Business risk scoring** from segment data, customer concentration and industry tables.
- A Streamlit dashboard over the outputs.

## Run it

```bash
pip install -r requirements.txt
python run.py            # uses cached filings in data/raw (downloads anything missing)
python run.py --refresh  # re-download everything from SEC
python -m pytest -q      # 60 tests, no network needed
```

Or with Docker, no Python setup (image published to GitHub Packages on each release):

```bash
docker run --rm -v "$PWD/out:/app/outputs" ghcr.io/smadhu6364-beep/irish-corporate-credit
```

The tests use a made-up company ("TestCo", [tests/conftest.py](tests/conftest.py)). Its numbers can be checked by hand, and it includes the traps found in real filings: a quarterly value inside a 10-K, a 10-Q value, a restated year, and a post-year-end debt jump.

## Data source

U.S. Securities and Exchange Commission, EDGAR company facts and submissions APIs (`data.sec.gov`), public domain. S&P ratio bands are from S&P Global Ratings' published corporate methodology (financial risk profile, standard volatility table).
