"""The ten worked cases: what each filing says, whether the amounts tie, and what is still open."""

import csv
from datetime import date
import hashlib
import html
import json
from pathlib import Path
import re
import sqlite3

from engine.config import CACHE_DIR, DATA_DIR
from engine.pages import ledger, note_path, read
from engine.staircase import MINUS, accepted, filing_url, long_date, millions, month_year, pct, staircase, statement_pages


def one(conn: sqlite3.Connection, sql: str, *args):
    """A worked case must not silently pick between two amounts."""
    rows = conn.execute(sql, args).fetchall()
    if len(rows) != 1:
        raise ValueError(f"Expected one row for {args}, found {len(rows)}")
    return rows[0]


def signoffs(path: Path | None = None) -> dict[str, dict]:
    """Rows a person has completed, as {item: {on, by, seal}}. A row missing its name, date or seal stays unsigned."""
    signed = {}
    with (path or DATA_DIR / "signoff.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            by, on, seal = ((row.get(k) or "").strip() for k in ("signed_by", "signed_on", "seal"))
            if by and on and seal:
                signed[row["item"]] = dict(on=date.fromisoformat(on).isoformat(), by=by, seal=seal)
    return signed


def reviewer_notes(path: Path | None = None) -> dict[str, list[dict]]:
    """The questions a reviewer answers in their own words. Blank until somebody does."""
    notes = {}
    with (path or DATA_DIR / "reviewer_notes.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            notes.setdefault(row["item"], []).append(dict(question=row["question"], answer=(row["answer"] or "").strip()))
    return notes


def seal(case: dict) -> str:
    """What a signature covers: the company, the year, the note, and every amount and rate on the page.
    Change one of them and the signature no longer fits. Rewording a sentence does not break it."""
    seen = [case[k] for k in ("id", "eid", "fy_end", "quote", "tie", "rates", "table", "bridge", "like_for_like")]
    return hashlib.sha256(json.dumps(seen, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def amounts(entries: list[dict] | None = None) -> dict[tuple[str, str], float]:
    """The amounts the cases quote from notes, keyed by case and name. All of them come from data/source_check.csv."""
    return {(e["used_in"].removeprefix("case "), e["amount"]): float(e["usd"])
            for e in (entries or ledger()) if e["used_in"].startswith("case ")}


def to_read(conn: sqlite3.Connection, case: dict) -> list[dict]:
    """The amounts behind a case: the ones quoted from its notes, and the three behind its growth rates."""
    entries = ledger()
    own = [e for e in entries if e["used_in"] == f"case {case['id']}"]
    ticker, = one(conn, "SELECT ticker FROM issuers WHERE eid = ?", case["eid"])
    return own + [e for e in entries if e["used_in"] in ("error", "matched to the page") and (e["ticker"], e["fiscal_year_end"]) == (ticker, case["fy_end"])]


def quoted(proof: dict, cache: Path) -> dict:
    """Read the passage off the SEC page. Nothing is typed in: each figure is found by its row and its column."""
    shown = dict(say=proof.get("say", ""), columns=proof.get("columns", []), rows=[], where=proof["where"], url=proof["url"], ok=False)
    if "fact" in proof:
        path = cache / "companyfacts" / f"CIK{proof['eid']:010d}.json"
        if path.exists():
            held = json.loads(path.read_text(encoding="utf-8"))["facts"]["us-gaap"][proof["tag"]]["units"]["USD"]
            shown.update(rows=[[f"{proof['fact']['val']:,}", *(proof["fact"][k] for k in proof["show"])]],
                         ok=any(proof["fact"].items() <= row.items() for row in held))
        return shown
    path = note_path(proof["url"], cache)
    if not path.exists():
        return shown
    page = path.read_text(encoding="utf-8")
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())
    try:
        for row in proof.get("rows", []):
            cells = [read(page, row["row"], [head, *([row["heading"]] if "heading" in row else [])])[0].lstrip("$") for head in proof["columns"][1:]]
            shown["rows"].append([row["label"], *cells])
    except ValueError:
        return shown | dict(rows=[])
    return shown | dict(ok=all(part in text for part in shown["say"].split(" … ")))


def _line(label: str, value: str, kind: str = "") -> dict:
    return dict(label=label, value=value, kind=kind)


def _tie(rows: list[tuple[str, float]], expected: float, actual: float, actual_label: str, places: int) -> tuple[list, float]:
    """Show the subtraction the way an analyst would write it, down to what is left unexplained."""
    residual = actual - expected
    lines = [_line(label, millions(usd, places), "less" if i else "") for i, (label, usd) in enumerate(rows)]
    lines += [_line("What should be left", millions(expected, places), "sum"),
              _line(actual_label, millions(actual, places)),
              _line("Difference", millions(residual, places) if residual else "0", "gap" if residual else "zero")]
    return lines, residual


def _recast(conn, case, proof, read_from: dict) -> dict:
    """First and latest revenue for the year, both growth rates, and the bridge between the two amounts."""
    eid, end, cid = proof["eid"], proof["fy_end"], case["id"]
    start, first, last, first_accn, last_accn, first_filed, last_filed = one(
        conn, 'SELECT start,first_val,last_val,first_accn,last_accn,first_filed,last_filed FROM revision WHERE eid=? AND "end"=?', eid, end)
    latest, paired, gap = one(conn, 'SELECT g_overwrite,g_same_filing,gap_bps FROM growth WHERE eid=? AND "end"=?', eid, end)
    places, bridge = 1 if cid == "gpn" else 0, None
    facts = dict(first=millions(first, places), last=millions(last, places), change=millions(abs(last - first), places),
                 g_latest=pct(latest).lstrip("+" + MINUS), g_filing=pct(paired).lstrip("+" + MINUS))
    label = "Fiscal " if end[5:7] != "12" else ""
    year = {"jnj": "2021"}.get(cid, end[:4])
    was = f"{label}{year} revenue, 10-K filed {long_date(first_filed)}"
    now = f"{label}{year} revenue, 10-K filed {long_date(last_filed)}"
    if cid == "bac":
        # Nothing was sold, so there is no amount to subtract. The two statements show which line moved and what it did to profit.
        bridge, old, new = _line_by_line(read_from, cid, first, last, places, {
            "net interest income": "Net interest income", "fees": "Fees and commissions", "market making": "Market making and similar activities",
            "other income": "Other income (loss)"})
        moved = [k for k in old if old[k] != new[k]]
        if moved != ["other income"]:
            raise ValueError(f"The change is not in one line: {moved}")
        tax, tax_now, net, net_now = (read_from[cid, name] for name in ("old tax", "new tax", "old net income", "new net income"))
        tie, residual = _tie([("Change in revenue", last - first), ("Less the change in income tax expense", tax_now - tax)], last - first - (tax_now - tax),
                             net_now - net, f"Net income went from {millions(net)} to {millions(net_now)}", places)
        tie[2]["label"] = "Expected change in net income"
        facts.update(tax=millions(tax_now - tax), net=millions(abs(net_now - net)))
    else:
        removed = read_from[cid, "removed"]
        tie, residual = _tie([(was, first), ("Less the business that left, from the note", removed)],
                             first - removed, last, now, places)
        facts.update(removed=millions(removed, places), residual=millions(abs(residual), places))
    if cid == "gpn":
        # What Issuer Solutions sold outside the company, less the part that moved into Merchant Solutions.
        bridge, old, new = _line_by_line(read_from, cid, first, last, places, {
            "merchant": "Merchant Solutions", "issuer": "Issuer Solutions", "consumer": "Consumer Solutions", "between segments": "Sales between segments, taken out"})
        bridge["note"] = (f"The two reports' segment tables add up to both totals. The note's {millions(removed, 1)} is "
                          f"{millions(removed - (first - last), 1)} more than the revenue that left.")
        facts.update(kept=millions(new["merchant"] - old["merchant"], 1), gone=millions(new["between segments"] - old["between segments"], 1), issuer=millions(old["issuer"], 1))
    if cid in ("bax", "ge"):
        facts["middle"] = millions(_middle(conn, eid, start, end, first, last))
    if cid == "ge":
        facts.update(_ge_paths(conn))
        inside = -read_from[cid, "aerospace sales to other segments"]
        facts.update(inside=millions(inside), rest=millions(removed - (first - last) - inside))
        bridge = dict(title="How much of the gap is accounted for", columns=["2022, $ millions", ""], note="",
                      rows=[["The two businesses, from the note", millions(removed)], ["Drop in reported revenue", millions(first - last)],
                            ["Difference", facts["residual"]], ["Aerospace sales to other GE segments, taken out of the first total", facts["inside"]],
                            ["Still unexplained", facts["rest"]]])
    heading, state = "The difference, to the dollar", "Ties to the dollar"
    if cid == "bac":
        heading, state = "Revenue rose, profit did not", "Traced to one line"
    elif residual:
        heading, state = "What does not add up", {"gpn": "${residual} million located, not confirmed", "ge": "${rest} million unexplained"}.get(
            cid, "${residual} million open").format(**facts)
    return dict(facts=facts, tie=tie, ties=not residual, residual=residual, heading=heading, state=state, bridge=bridge, moment=_moment(conn, eid, end, places),
                rates=dict(latest=pct(latest, 2), filing=pct(paired, 2), gap=f"{MINUS if gap < 0 else '+'}{abs(gap):,.0f}"),
                raw=dict(first=first, last=last, latest=latest, paired=paired, gap=gap))


def _moment(conn, eid: int, end: str, places: int) -> dict | None:
    """The minute the last change to this year became public, and the figure everybody had until then."""
    was, moment = None, None
    for accn, val in conn.execute('SELECT accn, val FROM v WHERE eid = ? AND "end" = ? ORDER BY filed, accn', (eid, end)):
        if was is not None and val != was:
            moment = dict(at=accepted(accn), old=millions(was, places), new=millions(val, places))
        was = val
    return moment if moment and moment["at"] else None


def _line_by_line(read_from: dict, cid: str, first: float, last: float, places: int, names: dict[str, str]) -> tuple[dict, dict, dict]:
    """One table for 2023 as two reports print it. Its lines have to add up to both totals, so it shows where the change sits."""
    old, new = ({k: read_from[cid, f"{which} {k}"] for k in names if (cid, f"{which} {k}") in read_from} for which in ("old", "new"))
    if sum(old.values()) != first or sum(new.values()) != last:
        raise ValueError(f"{cid}: the lines do not add up to total revenue")
    rows = [[label, millions(old[k], places), millions(new[k], places) if k in new else "", millions(new.get(k, 0) - old[k], places)] for k, label in names.items()]
    rows.append(["Total revenue", millions(first, places), millions(last, places), millions(last - first, places)])
    return dict(title="Where the change sits, line by line", columns=["2023, $ millions", "Report for 2024", "Report for 2025", "Change"], rows=rows, note=""), old, new


def _middle(conn, eid, start, end, first, last) -> float:
    """The amount between first and latest. GE's appeared in an 8-K, so read every form."""
    vals = [r[0] for r in conn.execute(
        """SELECT DISTINCT val FROM facts WHERE eid=? AND start=? AND "end"=? AND val NOT IN (?, ?)
           AND tag = (SELECT tag FROM v WHERE eid=? AND "end"=? ORDER BY filed LIMIT 1)""",
        (eid, start, end, first, last, eid, end))]
    if len(vals) != 1:
        raise ValueError(f"Expected one intermediate amount, found {vals}")
    return vals[0]


def _ge_paths(conn) -> dict:
    """2021 to 2023 three ways, with 2021 at 100. Two chain the growth rates that reports print, taking each year's
    newest or oldest pair. The third divides the endpoints, which come from two versions of the company."""
    def pair(year, rank):
        return one(conn, f"""SELECT val, prior_val FROM same_filing_pair
                             WHERE eid=40545 AND "end"=? AND {rank}=1""", f"{year}-12-31")
    chain = lambda rank: pair(2022, rank)[0] / pair(2022, rank)[1] * pair(2023, rank)[0] / pair(2023, rank)[1]
    newest, oldest = chain("rn"), chain("rn_early")
    direct = pair(2023, "rn")[0] / pair(2022, "rn")[1]
    paths = [("Chain rates from the newest reports", newest), ("Chain rates from the first reports", oldest), ("Divide the latest figures", direct)]
    return dict(chained=f"{newest - 1:.0%}", first_chained=f"{oldest - 1:.0%}", direct=f"{1 - direct:.0%}",
                paths=[dict(label=label, index=f"{100 * v:.3f}", width=f"{100 * v / 1.3:.2f}%", base=f"{100 / 1.3:.2f}%", change=pct(v - 1)) for label, v in paths])


def like_for_like(conn, read_from: dict) -> dict:
    """Remove the same two product lines from fiscal 2023, and prove the method on years BD did recast."""
    lines = lambda year: read_from["bdx", f"diagnostic {year}"] + read_from["bdx", f"biosciences {year}"]
    checks = []
    for year in (2024, 2025):
        first, last = one(conn, 'SELECT first_val,last_val FROM revision WHERE eid=10795 AND "end"=?', f"{year}-09-30")
        if first - lines(year) != last:
            raise ValueError(f"BDX fiscal {year} does not tie: {first - lines(year)} against {last}")
        checks.append([f"Fiscal {year}", millions(first), millions(lines(year)), millions(first - lines(year)), millions(last)])
    current, = one(conn, 'SELECT last_val FROM revision WHERE eid=10795 AND "end"=?', "2024-09-30")
    prior, = one(conn, 'SELECT last_val FROM revision WHERE eid=10795 AND "end"=?', "2023-09-30")
    base = prior - lines(2023)
    return dict(rate=pct(current / base - 1), exact=pct(current / base - 1, 2), raw=current / base - 1, base=millions(base), current=millions(current),
                formula=f"{millions(current)} ÷ ({millions(prior)} {MINUS} {millions(read_from['bdx', 'diagnostic 2023'])} {MINUS} "
                        f"{millions(read_from['bdx', 'biosciences 2023'])}) {MINUS} 1", checks=checks)


def _scope(conn, case, proof, read_from: dict) -> dict:
    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    rows, facts = [], {}
    for name, eid, accn in (("BlackRock 2024", 2012383, "0000950170-25-026584"),
                            ("MetLife 2025", 1099219, "0001099219-26-000013"),
                            ("ICE 2025", 1571949, "0001571949-26-000004")):
        total, end = one(conn, "SELECT val, fy_end FROM anchors WHERE eid=? AND accn=? AND status='VERIFIED'", eid, accn)
        tags = dict(conn.execute("""SELECT tag, val FROM facts WHERE eid=? AND accn=? AND "end"=? AND days BETWEEN 350 AND 380
                                    AND tag IN ('Revenues', ?)""", (eid, accn, end, contract)))
        rows.append([name, millions(tags["Revenues"]) if "Revenues" in tags else "not used", millions(tags[contract]), millions(total)])
        facts[eid] = (tags, total)
    net = read_from["scope", "after transaction costs"]
    return dict(facts=dict(blk_wrong=millions(facts[2012383][0]["Revenues"]), blk_right=millions(facts[2012383][1]),
                           ice_gross=millions(facts[1571949][1]), ice_net=millions(net)),
                table=dict(columns=["$ millions", "Tag: Revenues", "Tag: contract revenue", "Total revenue"], rows=rows),
                raw=dict(rows=facts, ice_net=net))


def _ntap(conn, case, proof, read_from: dict) -> dict:
    rows = conn.execute("""SELECT tag, start, "end", val FROM facts WHERE eid=1002047 AND accn='0000950170-23-027948'
                           AND "end"='2021-04-30' AND tag IN ('RevenueFromContractWithCustomerExcludingAssessedTax','OperatingIncomeLoss')
                           ORDER BY tag DESC, start""").fetchall()
    names = {"OperatingIncomeLoss": "Operating income"}
    return dict(facts=dict(revenue=millions(rows[0][3])), raw=rows,
                table=dict(columns=["As tagged in one 10-K", "Start", "End", "$ millions"],
                           rows=[[names.get(t, "Revenue"), long_date(s), long_date(e), millions(v)] for t, s, e, v in rows]))


def _adm(conn, case, proof, read_from: dict) -> dict:
    rows = conn.execute("""SELECT a."end", a.val, b.val FROM v a JOIN v b USING (eid, start, "end")
                           WHERE a.eid=7084 AND a.accn='0000007084-24-000009' AND b.accn='0000007084-24-000051'
                           ORDER BY a."end" DESC""").fetchall()
    return dict(facts={}, raw=rows, table=dict(
        columns=["Total revenue, $ millions", "Original 10-K", "Amended 10-K/A", "Difference in dollars"],
        rows=[[e[:4], millions(x), millions(y), f"{y - x:,.0f}"] for e, x, y in rows]))


def _edge(conn, case, proof, read_from: dict) -> dict:
    ferg = conn.execute("""SELECT start, "end", days, val FROM facts WHERE eid=2011641 AND form='10-KT' AND tag='Revenues'
                           AND days < 350 ORDER BY "end" DESC LIMIT 1""").fetchall()
    pld = conn.execute("""SELECT start, "end", days, val FROM facts WHERE eid=1045609 AND accn='0001193125-26-051453'
                          AND tag='Revenues' AND days < 100 AND start >= '2025-01-01' ORDER BY start""").fetchall()
    admitted, = one(conn, "SELECT COUNT(*) FROM v WHERE eid IN (2011641, 1045609) AND julianday(\"end\") - julianday(start) + 1 < 350")
    rows = [("Ferguson", *r) for r in ferg] + [("Prologis", *r) for r in pld]
    return dict(facts=dict(ferg_days=str(ferg[0][2])), raw=dict(rows=rows, admitted=admitted), table=dict(
        columns=["Labeled FY in the SEC file", "Start", "End", "Days", "$ millions"],
        rows=[[n, long_date(s), long_date(e), str(d), millions(v, 1)] for n, s, e, d, v in rows]))


TRAPS = {"scope": _scope, "ntap": _ntap, "adm": _adm, "edge": _edge}


def _links(conn, case, proof) -> list[dict]:
    """Every case ends with the pages a skeptic would open."""
    links = [] if "fact" in proof else [dict(text="The page quoted above", url=proof["url"])]
    if case["group"] == "recast":
        pages = statement_pages()
        row = one(conn, """SELECT last_accn, first_accn FROM revision WHERE eid=? AND "end"=?""", proof["eid"], proof["fy_end"])
        for accn, label in zip(row, ("Income statement, latest report", "Income statement, first report")):
            cik, = one(conn, "SELECT MIN(cik) FROM facts WHERE eid=? AND accn=?", proof["eid"], accn)
            links.append(dict(text=label, url=filing_url(cik, accn, pages.get(accn))))
    return links + [dict(text=t, url=u) for t, u in case["links"]]


def build_cases(conn, cache: Path = CACHE_DIR, signed: dict | None = None, notes: dict | None = None) -> list[dict]:
    records = json.loads((DATA_DIR / "core_cases.json").read_text(encoding="utf-8"))["cases"]
    evidence = json.loads((DATA_DIR / "case_evidence.json").read_text(encoding="utf-8"))
    signed = signoffs() if signed is None else signed
    notes = reviewer_notes() if notes is None else notes
    read_from = amounts()
    out = []
    for case in records:
        proof = evidence[case["id"]]
        detail = TRAPS.get(case["id"], _recast)(conn, case, proof, read_from)
        facts = detail["facts"]
        if case["id"] == "bdx":
            detail["like_for_like"] = like_for_like(conn, read_from)
            facts["like_for_like"] = detail["like_for_like"]["rate"].lstrip("+")
        ties = detail.get("ties", True)
        page = dict(
            id=case["id"], eid=proof["eid"], code=case["code"], group=case["group"], short=case["short"].format(**facts),
            title=case["title"].format(**facts), summary=case["summary"].format(**facts), open=case["open"].format(**facts),
            year=month_year(proof["fy_end"]), fy_end=proof["fy_end"], quote=quoted(proof, cache),
            tie=detail.get("tie"), ties=detail.get("ties"), heading=detail.get("heading"), state=detail.get("state"), rates=detail.get("rates"),
            table=detail.get("table"), bridge=detail.get("bridge"), moment=detail.get("moment"), like_for_like=detail.get("like_for_like"), paths=facts.get("paths"),
            links=_links(conn, case, proof), staircase=staircase(conn, proof["eid"]) if case["group"] == "recast" else None, raw=detail["raw"])
        page.update(seal=seal(page), read_back=str(len(to_read(conn, page))))
        mark = signed.get(case["id"])
        # A signature fits only the data it was given for. On a case that does not tie, it means "still open".
        fits = bool(mark and page["quote"]["ok"] and mark["seal"] == page["seal"])
        page.update(signed_on=long_date(mark["on"]) if fits else None, signed_by=mark["by"] if fits else None, outdated=bool(mark and not fits),
                    notes=[n for n in notes.get(case["id"], []) if n["answer"]] if fits else [],
                    status="open" if not (ties and page["quote"]["ok"]) else "signed" if fits else "ready")
        out.append(page)
    return out


def build_hero(conn, cases: list[dict]) -> dict:
    """Becton Dickinson as each filing arrived. Only the as-of date changes; every input is a filed number."""
    stairs = staircase(conn, 10795, "2024-11-01")
    ends = [y["end"] for y in stairs["years"]]
    first_ink = {f["filed_iso"]: f["ink"] for f in stairs["filings"]}
    row = {f["filed_iso"]: at for at, f in enumerate(stairs["filings"])}
    steps = []
    for filing in stairs["filings"]:
        cutoff = filing["filed_iso"]
        latest = {e: (v, d) for e, v, d in conn.execute(
            """SELECT "end", val, filed FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY "end" ORDER BY filed DESC, accn DESC) AS rn
               FROM v WHERE eid = 10795 AND filed BETWEEN '2024-11-01' AND ?) WHERE rn = 1""", (cutoff,))}
        growth = []
        for prior, end in zip([None, *ends], ends):
            if prior in latest and end in latest:
                rate = latest[end][0] / latest[prior][0] - 1
                mixed = first_ink[latest[end][1]] != first_ink[latest[prior][1]]
                growth.append(dict(rate=pct(rate), exact=pct(rate, 2), raw=rate, mixed=mixed,
                                   rows=[row[latest[end][1]], row[latest[prior][1]]]))
            else:
                growth.append(None)
        steps.append(dict(tab=month_year(cutoff), filed=filing["filed"],
                          latest=[dict(val=millions(latest[e][0]), ink=first_ink[latest[e][1]], row=row[latest[e][1]]) if e in latest else None for e in ends],
                          growth=growth))
    at = ends.index("2024-09-30")
    bdx = next(c for c in cases if c["id"] == "bdx")
    sql_rate, = one(conn, "SELECT g_overwrite FROM growth WHERE eid=10795 AND \"end\"='2024-09-30'")
    if steps[-1]["growth"][at]["raw"] != sql_rate:
        raise ValueError("The opening exhibit and the reconciliation table disagree")
    return dict(stairs=stairs, steps=steps, at=at, latest=steps[-1]["growth"][at]["rate"], filing=steps[0]["growth"][at]["rate"],
                latest_exact=bdx["rates"]["latest"], filing_exact=bdx["rates"]["filing"], like_for_like=bdx["like_for_like"])
