"""Lay annual reports out the way they print: a few lines, three years, newest first.

Every amount is a tagged fact from that report. Lines a report did not tag are left out, so a sheet is an excerpt.
"""

import sqlite3

from engine.staircase import accepted, filing_url, long_date, millions, month_year, statement_pages

LINES = (
    ("Cost of revenue", ("CostOfRevenue", "CostOfGoodsAndServicesSold")),
    ("Operating income", ("OperatingIncomeLoss",)),
)
# The words Becton Dickinson itself prints beside these amounts.
BD = {"Revenue": "Revenues", "Cost of revenue": "Cost of products sold"}


def _report(conn: sqlite3.Connection, eid: int, accn: str) -> dict:
    form, filed, cik = conn.execute("SELECT form, filed, MIN(cik) FROM facts WHERE eid = ? AND accn = ?", (eid, accn)).fetchone()
    return dict(form=form, filed=long_date(filed), accepted=accepted(accn), url=filing_url(cik, accn, statement_pages().get(accn)))


def _printed(conn: sqlite3.Connection, eid: int, accn: str) -> dict[str, float]:
    return dict(conn.execute('SELECT "end", val FROM v WHERE eid = ? AND accn = ? ORDER BY "end" DESC', (eid, accn)))


def sheet(conn: sqlite3.Connection, eid: int, accn: str, words: dict | None = None, places: int = 0) -> dict:
    revenue, words = _printed(conn, eid, accn), words or {}
    rows = [dict(label=words.get("Revenue", "Revenue"), cells=[millions(v, places) for v in revenue.values()])]
    for label, tags in LINES:
        for tag in tags:
            vals = dict(conn.execute('SELECT "end", val FROM facts WHERE eid = ? AND accn = ? AND tag = ? AND days BETWEEN 350 AND 380',
                                     (eid, accn, tag)))
            if all(end in vals for end in revenue):
                rows.append(dict(label=words.get(label, label), cells=[millions(vals[end], places) for end in revenue]))
                break
    return _report(conn, eid, accn) | dict(ends=list(revenue), years=[end[:4] for end in revenue], rows=rows)


def side_by_side(conn: sqlite3.Connection, eid: int, circled: list[tuple[str, str, str]], places: int = 0) -> dict:
    """Revenue in two or three reports, one line each, with the same year in the same column.

    `circled` names the cells a growth rate divides, as (report, year end, ink). Newer reports go on top.
    """
    reports = list(dict.fromkeys(accn for accn, _, _ in circled))
    printed = {accn: _printed(conn, eid, accn) for accn in reports}
    ends = sorted({end for vals in printed.values() for end in vals}, reverse=True)
    rows = [_report(conn, eid, accn) | dict(cells=[
        dict(val=millions(printed[accn][end], places), ink=next((i for a, e, i in circled if (a, e) == (accn, end)), "")) if end in printed[accn] else None
        for end in ends]) for accn in reports]
    return dict(columns=[month_year(end) for end in ends], rows=rows)
