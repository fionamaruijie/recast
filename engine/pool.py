"""Choose the sample: the 500 largest listed filers by public float, plus three added by hand."""

import csv
from datetime import date
import json
from pathlib import Path
import sqlite3

from engine.config import (
    AS_OF,
    ASSET_FRAMES,
    CACHE_DIR,
    DATA_DIR,
    FLOAT_FRAMES,
    N_CANDIDATES,
    N_POOL,
    RECENT_10K_CUTOFF,
    ROOT,
    SCALE_LIMIT,
)
from engine.fetch import fetch_batch, frame_jobs

EXTRA_FIXTURE_CIKS = (
    10795,    # BDX
    10456,    # BAX
    200406,   # JNJ
    70858,    # BAC
    1123360,  # GPN
    40545,    # GE
    2012383,  # BLK new
    1364742,  # BLK old
    1099219,  # MET
    1571949,  # ICE
    1002047,  # NTAP
    7084,     # ADM
    2011641,  # FERG new
    1832433,  # FERG old
    1045609,  # PLD
    36270,    # M&T (MTB)
    100885,   # UNP
    2115436,  # XOM new
    34088,    # XOM old
)


def load_lineage() -> tuple[dict[int, int], dict[int, dict[str, str]], dict[int, list[int]]]:
    old_to_new: dict[int, int] = {}
    by_new: dict[int, dict[str, str]] = {}
    eid_ciks: dict[int, list[int]] = {}
    with (DATA_DIR / "lineage.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            old_c = int(row["old_cik"])
            new_c = int(row["new_cik"])
            old_to_new[old_c] = new_c
            by_new[new_c] = row
            eid_ciks.setdefault(new_c, [new_c])
            if old_c not in eid_ciks[new_c]:
                eid_ciks[new_c].append(old_c)
    return old_to_new, by_new, eid_ciks


def load_added() -> list[tuple[int, str]]:
    """Three companies included by choice, whatever their size."""
    with (DATA_DIR / "added_issuers.csv").open(encoding="utf-8") as fh:
        return [(int(row["cik"]), row["ticker"]) for row in csv.DictReader(fh)]


def read_latest_frame_metric(prefix: str, frames: list[str]) -> dict[int, tuple[str, float]]:
    by_cik: dict[int, tuple[str, float]] = {}
    for frame in frames:
        path = CACHE_DIR / "frames" / f"{prefix}_{frame}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        for item in payload.get("data", []):
            cik = int(item["cik"])
            end_dt = str(item.get("end") or "")
            val = float(item["val"])
            prev = by_cik.get(cik)
            if prev is None or end_dt >= prev[0]:
                by_cik[cik] = (end_dt, val)
    return by_cik


def merge_by_eid(
    by_cik: dict[int, tuple[str, float]],
    old_to_new: dict[int, int],
) -> dict[int, float]:
    merged: dict[int, tuple[str, float]] = {}
    for cik, (end_dt, val) in by_cik.items():
        eid = old_to_new.get(cik, cik)
        prev = merged.get(eid)
        if prev is None or end_dt >= prev[0]:
            merged[eid] = (end_dt, val)
    return {eid: val for eid, (_, val) in merged.items()}


def sub_path(cik: int) -> Path:
    return CACHE_DIR / "submissions" / f"CIK{cik:010d}.json"


def facts_path(cik: int) -> Path:
    return CACHE_DIR / "companyfacts" / f"CIK{cik:010d}.json"


def read_sub(cik: int) -> dict | None:
    p = sub_path(cik)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def has_recent_annual(subs: list[dict]) -> bool:
    for s in subs:
        rec = s.get("filings", {}).get("recent", {})
        forms = rec.get("form", [])
        dates = rec.get("filingDate", [])
        for form, fdate in zip(forms, dates):
            if form in ("10-K", "10-KT") and RECENT_10K_CUTOFF <= fdate <= AS_OF:
                return True
    return False


def successor_exception(row: dict, sub: dict, as_of: date) -> bool:
    """Require a dated successor registration in this CIK's own SEC submissions."""
    if sub.get("tickers") or not row.get("new_registrant_filed") or not row.get("evidence_url"):
        return False
    if int(sub.get("cik") or 0) != int(row["new_cik"]):
        return False
    filed = row["new_registrant_filed"]
    if not 0 <= (as_of - date.fromisoformat(filed)).days < 120:
        return False
    recent = sub.get("filings", {}).get("recent", {})
    for form, day, accn, doc in zip(*(recent.get(key, []) for key in
                                       ("form", "filingDate", "accessionNumber", "primaryDocument"))):
        if form == "8-K12B" and day == filed and doc:
            url = f"https://www.sec.gov/Archives/edgar/data/{int(sub['cik'])}/{accn.replace('-', '')}/{doc}"
            if row["evidence_url"] == url:
                return True
    return False


def valid_exchange(exchanges: list) -> bool:
    for ex in exchanges or []:
        if ex and str(ex).strip() and str(ex).strip().upper() != "OTC":
            return True
    return False


def corrected_float(reported: float, assets: float) -> tuple[float, int]:
    """Some cover pages state public float in thousands. A float above 40 times assets is one of those."""
    return (reported / 1000.0, 1) if reported > SCALE_LIMIT * assets else (reported, 0)


def build_pool(conn: sqlite3.Connection, do_fetch: bool) -> list[int]:
    if do_fetch:
        fetch_batch(frame_jobs())

    old_to_new, by_new, eid_ciks = load_lineage()
    added = load_added()

    float_by_eid = merge_by_eid(read_latest_frame_metric("float", FLOAT_FRAMES), old_to_new)
    assets_by_eid = merge_by_eid(read_latest_frame_metric("assets", ASSET_FRAMES), old_to_new)

    top_candidates = sorted(float_by_eid.items(), key=lambda kv: kv[1], reverse=True)[:N_CANDIDATES]
    needed_sub_ciks: set[int] = set(EXTRA_FIXTURE_CIKS)
    for eid, _ in top_candidates:
        for c in eid_ciks.get(eid, [eid]):
            needed_sub_ciks.add(c)
    for cik, _ in added:
        eid = old_to_new.get(cik, cik)
        for c in eid_ciks.get(eid, [eid]):
            needed_sub_ciks.add(c)

    if do_fetch:
        sub_jobs = [
            (f"https://data.sec.gov/submissions/CIK{c:010d}.json", sub_path(c))
            for c in sorted(needed_sub_ciks)
        ]
        fetch_batch(sub_jobs)

    as_of_dt = date.fromisoformat(AS_OF)
    eligible: list[dict] = []

    for eid, raw_float in top_candidates:
        ciks = eid_ciks.get(eid, [eid])
        new_sub = read_sub(eid)
        if new_sub is None:
            continue
        subs = [s for c in ciks if (s := read_sub(c)) is not None]
        if not any(str(s.get("category") or "").startswith("Large accelerated filer") for s in subs):
            continue

        lin = by_new.get(eid)
        if lin and successor_exception(lin, new_sub, as_of_dt):
            old_sub = read_sub(int(lin["old_cik"]))
            if old_sub is None or not has_recent_annual([old_sub]):
                continue
            ticker = lin["ticker"].strip()
            sic = str(new_sub.get("sic") or old_sub.get("sic") or "").strip()
            name = str(new_sub.get("name") or old_sub.get("name") or ticker).strip()
        else:
            tickers = new_sub.get("tickers") or []
            exchanges = new_sub.get("exchanges") or []
            if not tickers or not valid_exchange(exchanges):
                continue
            paired = [
                str(t).strip()
                for t, ex in zip(tickers, exchanges)
                if t and ex and str(ex).strip().upper() != "OTC"
            ] or [str(tickers[0]).strip()]
            common = [t for t in paired if "-" not in t]
            ticker = common[0] if common else paired[0]
            fallback_sic = next((str(s.get("sic") or "").strip() for s in subs if s.get("sic")), "")
            sic = str(new_sub.get("sic") or fallback_sic).strip()
            name = str(new_sub.get("name") or ticker).strip()

        if not sic or sic == "6221":
            continue
        if not has_recent_annual(subs):
            continue
        assets_val = assets_by_eid.get(eid)
        if assets_val is None or assets_val <= 0:
            continue

        adj_float, scale_fixed = corrected_float(raw_float, assets_val)

        eligible.append(
            {
                "eid": eid,
                "ticker": ticker,
                "name": name,
                "sic": sic,
                "float_usd": adj_float,
                "assets_usd": assets_val,
                "scale_fixed": scale_fixed,
                "source": "POOL",
            }
        )

    eligible.sort(key=lambda r: r["float_usd"], reverse=True)
    selected = eligible[:N_POOL]
    selected_eids = {r["eid"] for r in selected}

    for cik, ticker in added:
        eid = old_to_new.get(cik, cik)
        if eid in selected_eids:
            continue
        s = read_sub(eid)
        name = str((s or {}).get("name") or ticker).strip()
        sic = str((s or {}).get("sic") or "").strip() or None
        raw_fl = float_by_eid.get(eid)
        as_val = assets_by_eid.get(eid)
        sc_fix = 0
        if raw_fl is not None and as_val and as_val > 0:
            raw_fl, sc_fix = corrected_float(raw_fl, as_val)
        selected.append(
            {
                "eid": eid,
                "ticker": ticker,
                "name": name,
                "sic": sic,
                "float_usd": raw_fl,
                "assets_usd": as_val,
                "scale_fixed": sc_fix,
                "source": "ADDED",
            }
        )
        selected_eids.add(eid)

    conn.executescript((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
    conn.execute("DELETE FROM pool_audit")
    conn.executemany("INSERT INTO pool_audit VALUES (:eid, :scale_fixed)", eligible)
    conn.execute("DELETE FROM issuers")
    conn.executemany(
        """INSERT INTO issuers(eid, ticker, name, sic, float_usd, assets_usd, scale_fixed, source)
           VALUES (:eid, :ticker, :name, :sic, :float_usd, :assets_usd, :scale_fixed, :source)""",
        selected,
    )
    conn.commit()

    fact_ciks: set[int] = set(EXTRA_FIXTURE_CIKS)
    for eid in selected_eids:
        for c in eid_ciks.get(eid, [eid]):
            fact_ciks.add(c)

    if do_fetch:
        fact_jobs = [
            (f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json", facts_path(c))
            for c in sorted(fact_ciks)
        ]
        fetch_batch(fact_jobs)

    print(
        f"[pool] eligible={len(eligible)} pool={min(len(eligible), N_POOL)} "
        f"total_issuers={len(selected)} scale_fixed={sum(r['scale_fixed'] for r in eligible)}"
    )
    return sorted(selected_eids)
