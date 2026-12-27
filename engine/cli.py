"""Show one company in the terminal: python -m engine.cli BDX"""

import sqlite3
import sys

from engine.config import DB_PATH
from engine.history_display import summaries
from engine.staircase import filing_url, long_date, pct, staircase, statement_pages

LEADS = {
    "DISCONTINUED_OPERATIONS": "The newer report shows discontinued operations for this year. Start with that note.",
    "OTHER_CHANGE": "The newer report does not show a business leaving. Look for a change in accounting or presentation, or a correction.",
}


def table(stairs: dict) -> None:
    def line(label: str, cells: list[str]) -> None:
        print(f"{label:<24}" + "".join(f"{c:>11}" for c in cells))

    line("fiscal year ended", [y["label"] for y in stairs["years"]])
    for f in stairs["filings"]:
        cells = [(c["val"] + ("*" if c["changed"] else "")) if c else "" for c in f["cells"]]
        line(f"{f['form']} {f['filed_iso']}", cells if f["ink"] else ["left out"])
    line("last figure on file", [c["val"] for c in stairs["latest"]])
    line("growth from those", [g["latest"] if g else "" for g in stairs["growth"]])
    line("growth in one report", [g["filing"] if g else "" for g in stairs["growth"]])


def show(conn: sqlite3.Connection, query: str) -> int:
    found = conn.execute("SELECT eid, ticker, name FROM issuers WHERE UPPER(ticker) = ? OR CAST(eid AS TEXT) = ?",
                         (query.strip().upper(),) * 2).fetchone()
    if found is None:
        print(f"{query} is not in the sample.", file=sys.stderr)
        return 1
    eid, ticker, name = found
    print(f"{name} ({ticker}). Revenue as printed in each annual report, $ millions. * means the figure changed.\n")
    stairs = staircase(conn, eid)
    if stairs is None:
        print("NOT CHECKED  No report proves which line is total revenue.")
        return 0
    table(stairs)

    pages = statement_pages()
    leads = dict(conn.execute('SELECT "end", lead FROM exceptions WHERE eid = ?', (eid,)))
    calls = conn.execute(
        """SELECT d.verdict, g."end", g.g_overwrite, g.g_same_filing, g.gap_bps, g.same_filing_accn, c.last_accn
           FROM decision d JOIN growth g ON g.eid = d.eid AND g.start = d.start AND g."end" = d."end"
           JOIN revision c ON c.eid = g.eid AND c.start = g.start AND c."end" = g."end"
           WHERE d.eid = ? AND d.verdict <> 'PUBLISH' ORDER BY g."end" """, (eid,)).fetchall()
    history = summaries(conn,eid=eid) if calls else {}
    for call, end, latest, printed, gap, paired_accn, last_accn in calls:
        print(f"\n{call}  Year ended {long_date(end)}: {pct(latest, 2)} from the latest figures, {pct(printed, 2)} in the last paired income statement. "
              f"Gap {gap:+,.1f} basis points.")
        print("      " + ("Processing fees moved from expenses to contra-revenue. Discontinued results were unchanged."
                          if history.get((ticker,end),{}).get("bank_source") else LEADS.get(leads.get(end), "Compare the two reports.") if call == "HOLD" else
                          "A newer report changed this year, but only by rounding: growth still matches a report to half a basis point."))
        if h := history.get((ticker,end)):
            print(f"      Historical display only: {h['display']} from one 10-K filed {h['filed']}. Mixed rate stays on hold. {h['url']}")
            if h.get('bank_source'):
                print(f"      Selected financial data ($ millions): {h['amounts']}. Earlier schedule: {h['bank_source']}")
            if h.get('fee_source'):
                print(f"      Two-year fee reconciliation. Earlier filing: {h['fee_source']}")
            if h['changed']:
                print(f"      Summary corrected from {h['mixed_display']}. Second report: {h['confirmation']}")
        for label, accn in (("newer", last_accn), ("older", paired_accn)):
            cik, = conn.execute("SELECT MIN(cik) FROM facts WHERE eid = ? AND accn = ?", (eid, accn)).fetchone()
            print(f"      {label:<8} {filing_url(cik, accn, pages.get(accn))}")

    if conn.execute("SELECT 1 FROM anchors WHERE eid = ? AND rule = 'FACE'", (eid,)).fetchone():
        print("\nIts revenue line was matched to the statement page, not proven by arithmetic, so it is left out of every count.")
    total, left_out = conn.execute("SELECT COUNT(*), SUM(status <> 'VERIFIED') FROM anchors WHERE eid = ?", (eid,)).fetchone()
    if left_out:
        print(f"\nNOT FULLY CHECKED  {left_out} of {total} annual reports could not prove their revenue line, so a change may be missing.")
        for end, latest, printed in conn.execute('SELECT "end", g_overwrite, g_same_filing FROM replication_errors WHERE eid = ?', (eid,)):
            print(f"      A simpler test finds one. Year ended {long_date(end)}: {pct(latest, 2)} from the latest figures, {pct(printed, 2)} in one report.")
    elif not any(call == "HOLD" for call, *_ in calls):
        rest = "Every other growth rate" if calls else "Every growth rate"
        print(f"\nPUBLISH  {rest} matches a report that prints both years.")
    return 0


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("Usage: python -m engine.cli TICKER [--demo]")
    path = DB_PATH.with_name("demo.db") if "--demo" in sys.argv[2:] else DB_PATH
    if not path.exists():
        sys.exit("Run make build first, or make demo and add --demo.")
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as conn:
        sys.exit(show(conn, sys.argv[1]))


if __name__ == "__main__":
    main()
