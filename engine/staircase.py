"""Lay one company's annual filings out as a staircase: a row per 10-K, a column per fiscal year.

Each 10-K prints about three years, so the rows step to the right. Reading down a column shows what
later filings did to a year. The bottom row keeps only the latest value, as a simple warehouse would.
"""

import csv
from datetime import date, datetime
from functools import cache
import sqlite3

from engine.config import DATA_DIR

MINUS = "\u2212"


def month_year(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%b %Y")


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


def accepted(accn: str) -> str:
    """When EDGAR took the filing in, Eastern time. That minute is when the old number stopped being the latest one."""
    stamp = _accepted().get(accn)
    if not stamp:
        return ""
    at = datetime.fromisoformat(stamp)
    return f"{at:%b} {at.day}, {at.year}, {at.hour % 12 or 12}:{at:%M} {'a.m.' if at.hour < 12 else 'p.m.'} ET"


@cache
def _accepted() -> dict[str, str]:
    with (DATA_DIR / "accepted_et.csv").open(encoding="utf-8") as fh:
        return {r["accession"]: r["accepted_et"] for r in csv.DictReader(fh)}


def pct(value: float | None, places: int = 1) -> str | None:
    if value is None:
        return None
    shown = f"{abs(value) * 100:,.{places}f}%"
    return (MINUS if value < 0 else "+") + shown


def millions(usd: float, places: int = 0) -> str:
    return (MINUS if usd < 0 else "") + f"{abs(usd) / 1e6:,.{places}f}"


def _places(values: list[float]) -> int:
    """Show a decimal only for smaller companies that report one."""
    small = max(values, default=0) < 10e9
    return int(small and any(abs(v / 1e6 - round(v / 1e6)) >= 0.05 for v in values))


def statement_pages() -> dict[str, str]:
    """Income statement page inside a filing, for every filing matched by eye-readable label and amount."""
    with (DATA_DIR / "statement_pages.csv").open(encoding="utf-8") as fh:
        return {r["accn"]: r["page"] for r in csv.DictReader(fh)}


def filing_url(cik: int, accn: str, page: str | None = None) -> str:
    folder = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/"
    return folder + (page or f"{accn}-index.htm")


def _versions(filings: list[dict]) -> None:
    """Number the versions of the company. A filing starts a new one when it changes a year already printed."""
    version, seen = 0, {}
    for f in filings:
        f["changed"] = {end for end, val in f["vals"].items()
                        if end in seen and abs(val - seen[end]) > max(2e6, abs(seen[end]) * 0.0005)}
        version += bool(f["changed"])
        f["version"] = version
        seen.update(f["vals"])


def staircase(conn: sqlite3.Connection, eid: int, since: str = "") -> dict | None:
    filings = [dict(accn=a, form=f, filed=d, proven=s == "VERIFIED", cik=cik, vals={})
               for a, f, d, s, cik in conn.execute(
                   """SELECT a.accn, a.form, a.filed, a.status,
                             (SELECT MIN(cik) FROM facts f WHERE f.eid = a.eid AND f.accn = a.accn)
                      FROM anchors a WHERE a.eid = ? AND a.filed >= ? ORDER BY a.filed, a.accn""", (eid, since))]
    by_accn = {f["accn"]: f for f in filings}
    for accn, end, val in conn.execute('SELECT accn, "end", val FROM v WHERE eid = ? AND filed >= ?', (eid, since)):
        by_accn[accn]["vals"][end] = val
    ends = sorted({end for f in filings for end in f["vals"]})
    if not ends:
        return None
    _versions(filings)
    newest = max(f["version"] for f in filings if f["vals"])
    ink = {newest: "b" if newest else "a", newest - 1: "a", newest - 2: "c", newest - 3: "d"}
    places = _places([v for f in filings for v in f["vals"].values()])
    pages = statement_pages()

    rows, latest = [], {}
    for at, f in enumerate(filings):
        for end, val in f["vals"].items():
            latest[end] = (val, ink[f["version"]], f["filed"], at)
        rows.append(dict(
            form=f["form"], filed=long_date(f["filed"]), filed_iso=f["filed"], accepted=accepted(f["accn"]), accn=f["accn"], proven=f["proven"],
            url=filing_url(f["cik"], f["accn"], pages.get(f["accn"])), ink=ink[f["version"]] if f["vals"] else "",
            cells=[dict(val=millions(f["vals"][e], places), changed=e in f["changed"]) if e in f["vals"] else None
                   for e in ends]))
    growth = {end: (own, paired, bad, abs(gap) >= 100) for end, own, paired, bad, gap in conn.execute(
        'SELECT "end", g_overwrite, g_same_filing, never_reported, gap_bps FROM growth WHERE eid = ?', (eid,))}
    def rate(prior: str, end: str) -> dict:
        """A growth rate and the rows its numbers sit in, so the page can point back at the filings."""
        latest_rate, filing_rate, unsupported, large = growth[end]
        both = max(at for at, f in enumerate(filings) if prior in f["vals"] and end in f["vals"])
        return dict(latest=pct(latest_rate), filing=pct(filing_rate), rows=[latest[end][3], latest[prior][3]], pair=both,
                    state=("broken" if large else "minor") if unsupported else "ok")

    return dict(
        years=[dict(end=e, label=month_year(e)) for e in ends],
        filings=rows,
        latest=[dict(val=millions(latest[e][0], places), ink=latest[e][1], filed=long_date(latest[e][2]), row=latest[e][3]) for e in ends],
        growth=[rate(prior, end) if prior and end in growth else None for prior, end in zip([None, *ends], ends)],
        versions=newest + 1,
    )
