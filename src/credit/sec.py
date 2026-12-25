"""Download and cache SEC EDGAR data.

Two public endpoints are used, both free and keyless:
  * submissions/CIK##########.json  -> company profile (name, state of incorporation, fiscal year end)
  * api/xbrl/companyfacts/CIK##########.json -> every XBRL fact the company has ever filed

SEC asks automated clients to send a descriptive User-Agent. Set SEC_USER_AGENT
in your environment to "your-app your-contact" if you run this at volume.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import requests

BASE = "https://data.sec.gov"
RAW_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"
USER_AGENT = os.environ.get("SEC_USER_AGENT", "irish-corporate-credit research@example.com")
IRELAND_CODE = "L2"  # EDGAR state/country code for Ireland

_last_call = 0.0


def _get(url: str) -> dict:
    """GET with a polite pause (SEC limit is 10 requests/second; we use ~4)."""
    global _last_call
    wait = 0.25 - (time.time() - _last_call)
    if wait > 0:
        time.sleep(wait)
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
    _last_call = time.time()
    resp.raise_for_status()
    return resp.json()


def _cached(kind: str, cik: int, url: str, refresh: bool) -> dict:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"{kind}_{cik:010d}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    data = _get(url)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def submissions(cik: int, refresh: bool = False) -> dict:
    return _cached("submissions", cik, f"{BASE}/submissions/CIK{cik:010d}.json", refresh)


def company_facts(cik: int, refresh: bool = False) -> dict:
    return _cached("companyfacts", cik, f"{BASE}/api/xbrl/companyfacts/CIK{cik:010d}.json", refresh)


def _strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def incorporation_from_10k(cik: int, refresh: bool = False) -> dict:
    """Read the incorporation country from the cover page of the latest 10-K.

    The SEC submissions record leaves stateOfIncorporation blank for some
    filers, so the legal source is used instead: the inline-XBRL cover tag
    dei:EntityIncorporationStateCountryCode on the 10-K itself.
    """
    path = RAW_DIR / f"incorporation_{cik:010d}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    recent = submissions(cik)["filings"]["recent"]
    i = next(k for k, form in enumerate(recent["form"]) if form == "10-K")
    accn = recent["accessionNumber"][i]
    url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/"
           f"{accn.replace('-', '')}/{recent['primaryDocument'][i]}")
    global _last_call
    time.sleep(max(0.0, 0.25 - (time.time() - _last_call)))
    html = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60).text
    _last_call = time.time()
    pos = html.find("EntityIncorporationStateCountryCode")
    value = None
    if pos != -1:
        start = html.find(">", pos) + 1
        end = html.find("</ix:nonNumeric>", start)
        value = _strip_tags(html[start:end]) if end != -1 else None
    out = {"accession": accn, "report_date": recent["reportDate"][i], "source_url": url,
           "incorporation_cover_value": value}
    path.write_text(json.dumps(out), encoding="utf-8")
    return out


def profile(cik: int, refresh: bool = False) -> dict:
    """Small, auditable profile pulled from the SEC submissions record and the 10-K cover."""
    s = submissions(cik, refresh)
    cover = incorporation_from_10k(cik, refresh)
    cover_value = (cover["incorporation_cover_value"] or "").strip()
    irish = s.get("stateOfIncorporation") == IRELAND_CODE or cover_value.lower() in ("ireland", IRELAND_CODE.lower())
    return {
        "cik": cik,
        "name": s.get("name"),
        "tickers": ",".join(s.get("tickers", [])),
        "sic": s.get("sic"),
        "sic_description": s.get("sicDescription"),
        "state_of_incorporation": s.get("stateOfIncorporation"),
        "fiscal_year_end": s.get("fiscalYearEnd"),
        "incorporation_10k_cover": cover_value or None,
        "incorporation_source": cover["source_url"],
        "irish_incorporated": irish,
    }
