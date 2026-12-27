"""Turn the reconciled database into static pages: SQLite -> site.json -> Jinja2 -> dist/.

Templates and scripts never calculate. Every amount and rate on a page is a string made here.
"""

import csv
import json
import os
from pathlib import Path
import shutil
import sqlite3
from statistics import median

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from engine.cases import build_cases, build_hero, reviewer_notes, signoffs
from engine.config import AS_OF, CACHE_DIR, DATA_DIR, DB_PATH, DIST_DIR, EVAL_DIR, ROOT, RULES, SITE_DIR
from engine.early_checks import preview
from engine.history_display import summaries
from engine.pages import ledger
from engine.sheets import BD, sheet, side_by_side
from engine.staircase import MINUS, filing_url, long_date, millions, month_year, pct, staircase, statement_pages
from eval import human
from eval.report import ai_report

# Growth rates on the chart of errors run from here to here.
AXIS = (-0.75, 0.60)
COUNTED = "eid NOT IN (SELECT eid FROM anchors WHERE rule = 'FACE')"  # hand-matched issuers never count


def display_names() -> dict[int, str]:
    with (DATA_DIR / "display_names.csv").open(encoding="utf-8") as fh:
        return {int(r["eid"]): r["name"] for r in csv.DictReader(fh)}


def points(bps: float) -> str:
    """100 basis points are one percentage point."""
    return f"{abs(bps) / 100:,.1f}"


def counts(conn: sqlite3.Connection) -> dict:
    def row(sql: str) -> tuple:
        return conn.execute(sql).fetchone()

    issuers, = row("SELECT COUNT(*) FROM issuers")
    pairs, checked = row(f"SELECT COUNT(*), COUNT(DISTINCT eid) FROM growth WHERE {COUNTED}")
    any_pairs, any_issuers, big, big_issuers = row(
        "SELECT COUNT(*), COUNT(DISTINCT eid), SUM(material), COUNT(DISTINCT CASE WHEN material THEN eid END) FROM exceptions")
    flips, flip_issuers, down_issuers, down_pairs = row(
        """SELECT COUNT(*), COUNT(DISTINCT eid), COUNT(DISTINCT CASE WHEN g_overwrite < 0 THEN eid END), SUM(g_overwrite < 0)
           FROM exceptions WHERE material AND sign_flip""")
    removed, = row("SELECT SUM(lead = 'DISCONTINUED_OPERATIONS') FROM exceptions WHERE material")
    tagged, = row("SELECT SUM(discontinued_tag) FROM exceptions WHERE material")
    held, caught, released = row(
        f"SELECT SUM(verdict <> 'PUBLISH'), SUM(verdict = 'HOLD'), SUM(verdict = 'RELEASE') FROM decision WHERE {COUNTED}")
    filings, proven = row(f"SELECT COUNT(*), SUM(status = 'VERIFIED') FROM anchors WHERE {COUNTED}")
    years, revised, revised_issuers = row(
        f"""SELECT COUNT(*), SUM(first_val <> last_val), COUNT(DISTINCT CASE WHEN first_val <> last_val THEN eid END)
            FROM revision WHERE {COUNTED}""")
    gaps = [abs(r[0]) for r in conn.execute("SELECT gap_bps FROM exceptions WHERE material")]
    raw = dict(issuers=issuers, pairs=pairs, checked=checked, any_pairs=any_pairs, any_issuers=any_issuers,
               big=big or 0, big_issuers=big_issuers, small=any_pairs - (big or 0), flips=flips, flip_issuers=flip_issuers,
               down_issuers=down_issuers, down_pairs=down_pairs or 0, removed=removed or 0,
               not_removed=(big or 0) - (removed or 0), tagged=tagged or 0, held=held, caught=caught, released=released,
               published=pairs - held, under=held - (big or 0),
               filings=filings, proven=proven or 0, unproven=filings - (proven or 0), years=years, revised=revised or 0,
               revised_issuers=revised_issuers)
    shown = {k: f"{v:,}" for k, v in raw.items()}
    shown.update(median_gap=points(median(gaps)) if gaps else "0.0",
                 proven_share=f"{(proven or 0) / filings:.0%}", big_share=f"{big_issuers / checked:.0%}" if checked else "0%",
                 one_in=str(round(checked / big_issuers)) if big_issuers else "0")
    return shown


def statement_check(conn: sqlite3.Connection) -> dict:
    """Every amount behind a large error was read on the SEC's own statement page. Stop if one was not."""
    entries = ledger()
    read = {(e["accession"], float(e["usd"])) for e in entries}
    needed = conn.execute("""SELECT last_accn, last_val FROM exceptions WHERE material
                             UNION ALL SELECT paired_accn, paired_val FROM exceptions WHERE material
                             UNION ALL SELECT paired_accn, paired_prior_val FROM exceptions WHERE material""").fetchall()
    if unread := set(needed) - read:
        raise ValueError(f"Not compared with the statement page yet: {sorted(unread)}")
    return dict(amounts=f"{len(needed):,}", filings=f"{len({accn for accn, _ in needed}):,}", all=f"{len(entries):,}",
                pages=f"{len({e['page'] for e in entries}):,}", on=long_date(max(e["read_on"] for e in entries)))


def _group(ticker: str, sic: str | None) -> str:
    """Broad groups from the SEC industry code. 3M carries a medical-device code and is left out."""
    code = str(sic or "")
    if code[:3] in ("283", "384", "385") or code.startswith("80"):
        return "other" if ticker == "MMM" else "health"
    return "finance" if code[:2] in ("60", "61", "62", "63", "64") else "other"


def _place(rate: float) -> str:
    """How far down the chart a growth rate sits."""
    lo, hi = AXIS
    return f"{(hi - rate) / (hi - lo) * 100:.2f}%"


LEADS = {
    "DISCONTINUED_OPERATIONS": "The newer report shows discontinued operations for this year. Start with that note.",
    "OTHER_CHANGE": "The newer report does not show a business leaving. Look for a change in accounting or presentation, or a correction.",
}


def missed(conn: sqlite3.Connection, names: dict) -> tuple[list[dict], list[str]]:
    """Large errors only the simpler test finds. At a company with left-out filings they are real gaps in the
    main count. At a fully proven company the tag itself changed meaning, so they are false alarms."""
    rows = conn.execute("""SELECT r.eid, i.ticker, r."end", r.g_overwrite, r.g_same_filing,
                                  (SELECT SUM(status <> 'VERIFIED') FROM anchors a WHERE a.eid = r.eid) AS left_out
                           FROM replication_errors r JOIN issuers i USING (eid)
                           WHERE r.eid IN (SELECT eid FROM growth) AND r.eid NOT IN (SELECT eid FROM exceptions WHERE material)
                             AND r.eid NOT IN (SELECT eid FROM anchors WHERE rule = 'FACE') ORDER BY i.ticker, r."end" """).fetchall()
    real = [dict(eid=eid, ticker=ticker, name=names[eid], end=end, year=month_year(end), latest=pct(latest), filing=pct(filing))
            for eid, ticker, end, latest, filing, left_out in rows if left_out]
    return real, sorted({names[r[0]] for r in rows if not r[5]})


def feed_answers() -> dict:
    """What the SEC's live frames service returned for each large error, looked up one by one."""
    with (DATA_DIR / "sec_feed_check.csv").open(encoding="utf-8") as fh:
        return {(r["ticker"], r["fiscal_year_end"]): (r["returned_usd"], r["returned_prior_usd"]) for r in csv.DictReader(fh)}


def feed_note(conn: sqlite3.Connection, e: dict, answers: dict) -> tuple[str, str]:
    """What that service does with this pair of years."""
    if not e["material"]:
        return "", ""
    now, before = answers[e["ticker"], e["end"]]
    if not now or not before:
        gone = "this fiscal year" if not now else "the year before"
        return "absent", f"The SEC's data feed returned no figure for {gone}, so it had nothing to divide."
    if (now, before) == (f"{e['last_val']:.0f}", f"{e['prior_last_val']:.0f}"):
        return "same", f"The SEC's data feed gives the same {pct(e['g_overwrite'])}."
    form, filed = conn.execute("SELECT form, filed FROM facts WHERE eid = ? AND start = ? AND \"end\" = ? AND val = ? ORDER BY filed LIMIT 1",
                               (e["eid"], e["prior_start"], e["prior_end"], float(before))).fetchone()
    return "updated", (f"The SEC's data feed holds a newer figure for the year before, from the {form} filed {long_date(filed)}, "
                       "so it does not repeat this error.")


def exception_rows(conn: sqlite3.Connection, names: dict, case_ids: dict) -> list[dict]:
    pages, answers = statement_pages(), feed_answers()
    rows = []
    cursor = conn.execute(
        """SELECT e.*, i.ticker, i.sic,
                  (SELECT MIN(cik) FROM facts f WHERE f.eid = e.eid AND f.accn = e.last_accn)   AS last_cik,
                  (SELECT MIN(cik) FROM facts f WHERE f.eid = e.eid AND f.accn = e.paired_accn) AS paired_cik
           FROM exceptions e JOIN issuers i USING (eid) ORDER BY ABS(e.gap_bps) DESC, i.ticker, e."end" """)
    keys = [c[0] for c in cursor.description]
    for record in cursor.fetchall():
        e = dict(zip(keys, record))
        places = 0 if max(e["last_val"], e["prior_last_val"]) >= 10e9 else 1
        feed, feed_text = feed_note(conn, e, answers)
        other = conn.execute("""SELECT a.form, a.filed FROM facts a JOIN facts b USING (eid, accn, tag)
                                WHERE a.eid = ? AND a.start = ? AND a."end" = ? AND a.val = ?
                                  AND b.start = ? AND b."end" = ? AND b.val = ? LIMIT 1""",
                             (e["eid"], e["start"], e["end"], e["last_val"], e["prior_start"], e["prior_end"], e["prior_last_val"])).fetchone()
        if e["material"] and not feed_text:
            raise ValueError(f"{e['ticker']} {e['end']}: no explanation for the SEC feed")
        rows.append(dict(
            ticker=e["ticker"], eid=str(e["eid"]), name=names[e["eid"]], end=e["end"], year=month_year(e["end"]),
            group=_group(e["ticker"], e["sic"]), big=bool(e["material"]), flip=bool(e["sign_flip"] and e["material"]),
            filing=pct(e["g_same_filing"]), latest=pct(e["g_overwrite"]), gap=points(e["gap_bps"]),
            filing_exact=pct(e["g_same_filing"], 2), latest_exact=pct(e["g_overwrite"], 2),
            gap_bps=f"{MINUS if e['gap_bps'] < 0 else '+'}{abs(e['gap_bps']):,.0f}",
            y_filing=_place(e["g_same_filing"]), y_latest=_place(e["g_overwrite"]),
            reports=side_by_side(conn, e["eid"], [
                (e["last_accn"], e["end"], "b"),
                (e["paired_accn"] if e["paired_prior_val"] == e["prior_last_val"] else e["prior_last_accn"], e["prior_end"], "a")], places) if e["material"] else None,
            paired_val=millions(e["paired_val"], places), paired_prior=millions(e["paired_prior_val"], places),
            last_val=millions(e["last_val"], places), prior_last=millions(e["prior_last_val"], places),
            paired_filed=long_date(e["paired_filed"]), last_filed=long_date(e["last_filed"]), prior_filed=long_date(e["prior_last_filed"]),
            paired_url=filing_url(e["paired_cik"], e["paired_accn"], pages.get(e["paired_accn"])),
            last_url=filing_url(e["last_cik"], e["last_accn"], pages.get(e["last_accn"])),
            lead=LEADS[e["lead"]], lead_code=e["lead"].lower(), marked=bool(e["sec_api_match"]), feed=feed, feed_text=feed_text,
            other=f"Both figures do stand side by side in the {other[0]} filed {long_date(other[1])}. No annual report prints them together." if other else "",
            case=case_ids.get((e["eid"], e["end"]), ""),
            usd=dict(paired=f"{e['paired_val']:.0f}", paired_prior=f"{e['paired_prior_val']:.0f}",
                     latest=f"{e['last_val']:.0f}", latest_prior=f"{e['prior_last_val']:.0f}"),
            accn=dict(paired=e["paired_accn"], latest=e["last_accn"], latest_prior=e["prior_last_accn"])))
    return rows


def _listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def companies(conn: sqlite3.Connection, names: dict, exceptions: list[dict], gaps: list[dict], next_up: list[dict]) -> list[dict]:
    """Every company in the sample gets an answer, including the ones that could not be fully checked."""
    by_issuer = {}
    for e in exceptions:
        by_issuer.setdefault(e["eid"], []).append(e)
    filed = {eid: (n, out) for eid, n, out in conn.execute("SELECT eid, COUNT(*), SUM(status <> 'VERIFIED') FROM anchors GROUP BY eid")}
    pairs = dict(conn.execute("SELECT eid, COUNT(*) FROM growth GROUP BY eid"))
    called = {}
    for eid, end, call in conn.execute('SELECT eid, "end", verdict FROM decision ORDER BY "end"'):
        called.setdefault(eid, {}).setdefault(call, []).append(month_year(end))
    matched = {r[0] for r in conn.execute("SELECT DISTINCT eid FROM anchors WHERE rule = 'FACE'")}
    revised = {r[0] for r in conn.execute("SELECT DISTINCT eid FROM revision WHERE first_val <> last_val")}
    out = []
    for eid, ticker, source in conn.execute("SELECT eid, ticker, source FROM issuers"):
        found, n, calls = by_issuer.get(str(eid), []), pairs.get(eid, 0), called.get(eid, {})
        held, rates = calls.get("HOLD", []), f"{n} growth rate{'s' if n != 1 else ''}"
        big = [e for e in found if e["big"]]
        if eid in matched:
            status, line = "hand", ("Its revenue line was matched to the statement page instead of proven by arithmetic, so it is left out of every count."
                                    + (f" Hold growth for the years ended {_listed(held)}." if held else ""))
        elif not n:
            status, line = "unproven", ("Not checked. The amounts tagged in its reports do not prove which line is total revenue, "
                                        "or no two years could be compared.")
        elif big:
            status, line = "broken", (f"Hold growth for the year{'s' if len(held) > 1 else ''} ended {_listed(held)}. "
                                      "The latest figures come from two versions of the company.")
        elif held:
            e = found[0]
            status, line = "small", (f"Hold the mixed rate for the year{'s' if len(held) > 1 else ''} ended {_listed(held)}. The latest figures give {e['latest_exact']} "
                                     f"and the report prints {e['filing_exact']}. The gap is under a point, but no report supports the first number.")
        elif filed[eid][1]:
            total, left_out = filed[eid]
            status, line = "partial", (f"Not fully checked. {left_out} of its {total} annual reports could not prove their revenue line, "
                                       "so a change may be missing from this table.")
            line += "".join(f" A simpler test finds one: for the year ended {g['year']}, growth is {g['filing']} inside one report and "
                            f"{g['latest']} from the latest figures." for g in gaps if g["eid"] == eid)
        elif calls.get("RELEASE"):
            status, line = "rewritten", (f"The year{'s' if len(calls['RELEASE']) > 1 else ''} ended {_listed(calls['RELEASE'])} changed by a rounding amount. "
                                         "Growth still matches a report to half a basis point.")
        elif eid in revised:
            status, line = "rewritten", f"At least one year was re-reported, and all {rates} still match a report." if n > 1 else "A year was re-reported, and the growth rate still matches a report."
        else:
            status, line = "clean", f"No year was re-reported. All {rates} match a report." if n > 1 else "No year was re-reported. The one growth rate matches a report."
        line += "".join(f" Its three quarters of {int(w['breaks']) + 2} no longer add up to nine months, so its next annual report is likely to break "
                        f"fiscal {w['breaks']}." for w in next_up if w["ticker"] == ticker)
        out.append(dict(ticker=ticker, name=names[eid], status=status, line=line, held=held, stairs=staircase(conn, eid),
                        found=[{k: e[k] for k in ("year", "filing", "latest", "gap", "lead", "case")} for e in found if e["big"]]))
    return sorted(out, key=lambda c: c["name"].casefold())


def opening(conn: sqlite3.Connection, hero: dict) -> dict:
    """The two Becton Dickinson reports behind the headline, and the two ways to divide their numbers."""
    row = conn.execute("""SELECT last_accn, paired_accn, last_val, paired_val, paired_prior_val, prior_last_val
                          FROM exceptions WHERE eid = 10795 AND "end" = '2024-09-30'""").fetchone()
    later, earlier = sheet(conn, 10795, row[0], BD), sheet(conn, 10795, row[1], BD)
    if row[4] != row[5]:
        raise ValueError("Both ways have to divide by the same fiscal 2023")
    return dict(later=later, earlier=earlier, reports=side_by_side(conn, 10795, [(row[0], "2024-09-30", "b"), (row[1], "2023-09-30", "a")]), now=millions(row[2]), was=millions(row[3]), prior=millions(row[4]),
                filing=hero["filing"], latest=hero["latest"])


def window(conn: sqlite3.Connection, eid: int = 10795) -> dict:
    """Becton Dickinson's annual reports one after another. At each one: the years it prints, the last figure on file
    for every year so far, and the growth rate those last figures give. Two inks in one rate mean two versions."""
    stairs = staircase(conn, eid)
    reports = [f for f in stairs["filings"] if f["ink"]]
    ends = [y["end"] for y in stairs["years"]]
    held, steps, labels = {}, [], [end[:4] for end in ends]
    for f in reports:
        fresh = {i: c["val"] for i, c in enumerate(f["cells"]) if c}
        raw = _latest_as_of(conn, eid, f["filed_iso"])
        held.update({i: dict(val=val, ink=f["ink"]) for i, val in fresh.items()})
        was = steps[-1]["growth"] if steps else [None] * len(ends)
        growth = []
        for i, end in enumerate(ends):
            if i and i in held and i - 1 in held:
                growth.append(dict(rate=pct(raw[end] / raw[ends[i - 1]] - 1), older=held[i - 1]["ink"], newer=held[i]["ink"]))
            else:
                growth.append(None)
        torn = next((i for i, g in enumerate(growth) if g and g["older"] != g["newer"] and was[i] and was[i]["older"] == was[i]["newer"]), None)
        say = (f"{labels[torn - 1]} has left the frame with its old figure, and {labels[torn]} has a new one. Divide them and {labels[torn]} "
               f"goes from {was[torn]['rate']} to {growth[torn]['rate']}." if torn is not None else
               "Three years, all from one report." if not steps else "This report repeats what was on file and adds a year.")
        steps.append(dict(filed=f["filed"], accepted=f["accepted"], say=say, torn=torn, first=min(fresh), printed=[fresh.get(i, "") for i in range(len(ends))],
                          held=[dict(held[i]) if i in held else None for i in range(len(ends))], growth=growth, url=f["url"]))
    return dict(years=labels, steps=steps)


def _latest_as_of(conn: sqlite3.Connection, eid: int, day: str) -> dict[str, float]:
    return dict(conn.execute("""SELECT "end", val FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY "end" ORDER BY filed DESC, accn DESC) AS rn
                                FROM v WHERE eid = ? AND filed <= ?) WHERE rn = 1""", (eid, day)))


def field(conn: sqlite3.Connection, names: dict, gaps: list[dict]) -> dict:
    """The dots of "How it was found". Rows the rule holds sit at the size of their error, in percentage points."""
    held = conn.execute(f"""SELECT h.eid, i.ticker, h."end", g.g_same_filing, g.g_overwrite, ABS(h.gap_bps) / 100
                            FROM hold_rule h JOIN growth g USING (eid, start, "end") JOIN issuers i USING (eid)
                            WHERE h.{COUNTED} ORDER BY ABS(h.gap_bps) DESC""").fetchall()
    dot = lambda eid, ticker, end, filing, latest, off: [names[eid], month_year(end), pct(filing), pct(latest), round(off, 3), f"{ticker}-{end}"]
    late = {(g["eid"], g["end"]) for g in gaps}
    more = conn.execute("""SELECT eid, ticker, "end", g_same_filing, g_overwrite, ABS(g_overwrite - g_same_filing) * 100
                           FROM replication_errors JOIN issuers USING (eid)""").fetchall()
    return dict(held=[dot(*r) for r in held], more=[dot(*r) for r in more if (r[0], r[2]) in late], axis=[0, 20, 40, 60, 80])


def verdict(conn: sqlite3.Connection, eid: int, end: str) -> str:
    """HOLD, RELEASE or PUBLISH, as decided once in reconcile.sql. Nothing else in the project makes this call."""
    return conn.execute('SELECT verdict FROM decision WHERE eid = ? AND "end" = ?', (eid, end)).fetchone()[0]


def judge(conn: sqlite3.Connection, eid: int, end: str, names: dict) -> dict:
    """One growth rate from latest values, set out the way a reviewer needs it: two figures, where each came from, the call."""
    ticker, rate, paired, cur, pri, cur_accn, pri_accn, pri_end, seen, seen_val = conn.execute(
        """SELECT i.ticker, g.g_overwrite, g.g_same_filing, c.last_val, p.last_val, c.last_accn, p.last_accn, g.prior_end, s.filed, s.val
           FROM growth g JOIN issuers i USING (eid)
           JOIN revision c ON c.eid = g.eid AND c.start = g.start AND c."end" = g."end"
           JOIN revision p ON p.eid = g.eid AND p.start = g.prior_start AND p."end" = g.prior_end
           JOIN same_filing_pair s ON s.eid = g.eid AND s."end" = g."end" AND s.rn = 1
           WHERE g.eid = ? AND g."end" = ?""", (eid, end)).fetchone()
    call, places = verdict(conn, eid, end), 0 if max(cur, pri) >= 10e9 else 1
    year, before = month_year(end), month_year(pri_end)
    why = {"HOLD": f"The newer report changed {year} from {millions(seen_val, places)} to {millions(cur, places)}, and it no longer prints {before}. "
                   f"The last report to print both years shows {pct(paired)}.",
           "RELEASE": f"The newer report changed {year} by a rounding amount. Growth still matches the report filed {long_date(seen)} to half a basis point.",
           "PUBLISH": f"The newer report repeats {millions(cur, places)} for {year}, so both figures describe the same company. The report filed {long_date(seen)} prints {pct(paired)}."}[call]
    inks = ("b", "a") if call == "HOLD" else ("a", "a")
    return dict(name=names[eid], ticker=ticker, year=year, end=end, rate=pct(rate), filing=pct(paired), answer="hold" if call == "HOLD" else "publish",
                current=millions(cur, places), prior=millions(pri, places), why=why,
                reports=side_by_side(conn, eid, [(cur_accn, end, inks[0]), (pri_accn, pri_end, inks[1])], places))


def desk(conn: sqlite3.Connection, names: dict, exceptions: list[dict]) -> list[dict]:
    """Six growth rates to judge. The list only names them. The answer comes from the same table as everything else."""
    known = {(e["ticker"], e["end"]): e for e in exceptions}
    with (DATA_DIR / "desk.csv").open(encoding="utf-8") as fh:
        wanted = [(r["ticker"], r["end"]) for r in csv.DictReader(fh)]
    out = []
    for ticker, end in wanted:
        found = conn.execute('SELECT eid FROM issuers JOIN growth USING (eid) WHERE ticker = ? AND "end" = ?', (ticker, end)).fetchone()
        if found is None:
            continue  # the offline demo carries fewer companies
        card = judge(conn, found[0], end, names)
        e = known.get((ticker, end), {})
        out.append(card | dict(lead=e.get("lead", ""), case=e.get("case", "")))
    return out


def _bars(quarters: list[float], six: float | None, nine: float) -> dict:
    """Three quarters laid end to end above the nine months printed beside them. The longer one fills the chart.
    The third quarter comes from the report that broke the sum. The second does too if its own six months did not add up."""
    already = six is not None and abs(quarters[0] + quarters[1] - six) > max(2e6, abs(six) * 0.0005)
    full = max(sum(quarters), nine)
    share = lambda usd: f"{100 * usd / full:.3f}%"
    blocks, at = [], 0.0
    for i, q in enumerate(quarters):
        blocks.append(dict(x=share(at), w=share(q), mid=share(at + q / 2), val=millions(q), ink="b" if i == 2 or i == 1 and already else "a"))
        at += q
    return dict(blocks=blocks, nine=share(nine), over=share(full - nine), over_mid=share((full + nine) / 2), nine_mid=share(nine / 2))


def watch(conn: sqlite3.Connection, names: dict) -> dict:
    """Companies whose quarters no longer add up to nine months and whose annual report is not out yet, and how often
    that warning was right before. The figures are tagged facts, and each was also read on the SEC page."""
    with (DATA_DIR / "watch_list.csv").open(encoding="utf-8") as fh:
        why = {r["ticker"]: r for r in csv.DictReader(fh)}
    read = {(e["ticker"], e["fiscal_year_end"], e["amount"]): (float(e["usd"]), e["page"]) for e in ledger() if e["used_in"] == "watch list"}
    rows = []
    for ticker, eid, end, filed, q1, q2, q3, six, nine, off_by in conn.execute(
            """SELECT i.ticker, q.eid, q."end", q.filed, q.q1, q.q2, q.q3, q.six_months, q.nine_months, q.off_by
               FROM quarter_check q JOIN early_warning w USING (eid, "end") JOIN issuers i USING (eid)
               WHERE q.broken AND w.report_accn IS NULL ORDER BY q.off_by / q.nine_months DESC""").fetchall():
        last_year = f"{int(end[:4]) - 1}{end[4:]}"
        before, after = (read[ticker, last_year, f"nine months, {k}"][0] for k in ("first printed", "printed a year later"))
        shown = [read[ticker, e, "three months"][0] for e in (f"{end[:4]}-03-31", f"{end[:4]}-06-30", f"{end[:4]}-09-30")]
        if [q1, q2, q3, nine] != [*shown, read[ticker, end, "nine months"][0]] or before == after:
            raise ValueError(f"{ticker}: the watch list does not match the pages it was read from")
        rows.append(dict(ticker=ticker, name=names[eid], filed=long_date(filed), bars=_bars([q1, q2, q3], six, nine), nine=millions(nine),
                         total=millions(q1 + q2 + q3), off_by=millions(off_by), was=millions(before), now=millions(after), cut=pct(after / before - 1, 0),
                         breaks=str(int(end[:4]) - 2), why=why[ticker]["what_left"], note=why[ticker]["note"], page=read[ticker, end, "nine months"][1]))
    tested, warned, right, silent, slipped = conn.execute(
        """SELECT COUNT(*), SUM(broken), SUM(broken AND error_followed), SUM(NOT broken), SUM(NOT broken AND error_followed)
           FROM early_warning WHERE report_proven""").fetchone()
    lead = [r[0] for r in conn.execute("SELECT julianday(report_filed) - julianday(filed) FROM early_warning WHERE broken AND report_proven")]
    record = [dict(name=names[eid], end=month_year(end), filed=long_date(filed), report=long_date(report) if report else "",
                   result="open" if not report else "right" if hit else "unproven") for eid, end, filed, report, hit in conn.execute(
        """SELECT eid, "end", filed, report_filed, error_followed FROM early_warning WHERE broken ORDER BY report_filed IS NULL, filed""")]
    past = conn.execute("""SELECT q.q1, q.q2, q.q3, q.six_months, q.nine_months, q.off_by, q.filed, w.report_filed FROM quarter_check q JOIN early_warning w USING (eid, "end")
                           WHERE q.eid = 10795 AND q.broken AND w.report_accn IS NOT NULL ORDER BY q."end" DESC LIMIT 1""").fetchone()
    bd = dict(bars=_bars(list(past[:3]), past[3], past[4]), nine=millions(past[4]), total=millions(sum(past[:3])), off_by=millions(past[5]),
              filed=long_date(past[6]), report=long_date(past[7])) if past else None
    checks, broken = conn.execute("SELECT COUNT(*), SUM(broken) FROM quarter_check").fetchone()
    errors, = conn.execute("SELECT COUNT(*) FROM exceptions WHERE material").fetchone()
    return dict(rows=rows, bd=bd, record=record, names=_listed([r["name"] for r in rows]) if rows else "", year=rows[0]["breaks"] if rows else "", due="March 1, 2027", checks=f"{checks:,}", broken=str(broken or 0), tested=f"{tested:,}", warned=str(warned or 0), right=str(right or 0),
                silent=f"{silent or 0:,}", slipped=str(slipped or 0), missed=str(errors - (right or 0)), errors=str(errors), days=f"{median(lead):.0f}" if lead else "0")


STATUS = {
    "VERIFIED": "The parts add up to one revenue line. Used.",
    "MISMATCH": "The parts were tagged but add up to something else. Left out.",
    "NO_IDENTITY": "Not enough parts were tagged to test. Left out.",
    "NO_TAG": "No standard revenue tag. Left out.",
    "DUAL_BASIS": "Two different totals both add up. Left out.",
    "CONFLICT": "One tag carries two amounts for the same year. Left out.",
}


def method(conn: sqlite3.Connection, gaps: list[dict], false_alarms: list[str]) -> dict:
    total, = conn.execute(f"SELECT COUNT(*) FROM anchors WHERE {COUNTED}").fetchone()
    statuses = [[f"{n:,}", f"{n / total:.1%}", STATUS[s]] for s, n in conn.execute(
        f"SELECT status, COUNT(*) FROM anchors WHERE {COUNTED} GROUP BY status ORDER BY COUNT(*) DESC")]
    banks = [[("Banks and lenders" if bank else "Everyone else"), f"{ok:,} of {n:,}", f"{ok / n:.0%}"] for bank, n, ok in conn.execute(
        f"""SELECT CAST(i.sic AS INTEGER) BETWEEN 6000 AND 6199 OR i.sic = '6712' AS bank, COUNT(*), SUM(a.status = 'VERIFIED')
            FROM anchors a JOIN issuers i USING (eid) WHERE a.{COUNTED} GROUP BY bank ORDER BY bank DESC""")]
    groups = {bool(p): r for p, *r in conn.execute(
        """SELECT eid IN (SELECT eid FROM growth), COUNT(*), SUM(pairs), SUM(material_pairs > 0), SUM(flipped_pairs > 0)
           FROM replication WHERE eid NOT IN (SELECT eid FROM anchors WHERE rule = 'FACE') GROUP BY 1""")}
    replication = [[label, f"{n:,}", f"{pairs:,}", f"{big:,}", f"{big / n:.1%}", f"{flip:,}"]
                   for label, (n, pairs, big, flip) in
                   ((label, groups[key]) for label, key in (("Companies in the main count", True), ("Companies left out of it", False)) if key in groups)]
    cutoffs = [[f"{bps:g}", *(f"{n or 0:,}" for n in conn.execute(
        f"""SELECT COUNT(*), SUM(ABS(g.gap_bps) >= 100) FROM growth g WHERE g.{COUNTED} AND NOT EXISTS (
              SELECT 1 FROM same_filing_pair z WHERE z.eid = g.eid AND z.start = g.start AND z."end" = g."end"
                AND z.prior_start = g.prior_start AND z.prior_end = g.prior_end
                AND ABS(z.growth - g.g_overwrite) <= ?)""", (bps / 1e4,)).fetchone())] for bps in (0.1, 0.5, 1, 5, 10)]
    exact, close, loose = conn.execute(
        f"""SELECT SUM(residual_usd = 0), SUM(residual_usd > 0 AND residual_usd <= 1e6), SUM(residual_usd > 1e6)
            FROM annual_proofs WHERE {COUNTED}""").fetchone()
    eligible, scaled = conn.execute("SELECT COUNT(*), SUM(scale_fixed) FROM pool_audit").fetchone()
    outside, = conn.execute(f"SELECT COUNT(*) FROM issuers WHERE {COUNTED} AND eid NOT IN (SELECT eid FROM growth)").fetchone()
    quarters, off, same = conn.execute("SELECT COUNT(*), SUM(broken), SUM(off_by = 0) FROM quarter_check").fetchone()
    return dict(statuses=statuses, banks=banks, replication=replication, quarters=dict(checks=f"{quarters:,}", broken=str(off or 0), exact=f"{same or 0:,}"),
                left_out_share=replication[1][4] if len(replication) > 1 else "", main_share=replication[0][4] if replication else "",
                missed=gaps, missed_companies=sorted({g["name"] for g in gaps}), false_alarms=false_alarms,
                outside=str(outside), left_out_companies=f"{groups[False][0]:,}" if False in groups else "0",
                proof=dict(exact=f"{exact or 0:,}", close=f"{close or 0:,}", loose=f"{loose or 0:,}"),
                pool=dict(eligible=f"{eligible:,}", scaled=f"{scaled or 0:,}"),
                identities=[" + ".join(_spaced(t) for t in rule) for rule in RULES], rule_sql=rule_sql(), cutoffs=cutoffs)


def rule_sql() -> str:
    """Show the rule as it runs, not a copy that can drift."""
    sql = (ROOT / "sql" / "reconcile.sql").read_text(encoding="utf-8")
    part = lambda name: sql[sql.index(f"CREATE {name}"):].split(";")[0] + ";"
    return part("VIEW hold_rule") + "\n\n" + part("TABLE decision")


def _spaced(tag: str) -> str:
    """CostsAndExpenses -> Costs and expenses, for people who do not read tag names."""
    short = {"IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": "PretaxIncome",
             "InterestIncomeExpenseNet": "NetInterestIncome", "OperatingIncomeLoss": "OperatingIncome",
             "SellingGeneralAndAdministrativeExpense": "SellingGeneralAndAdministrative"}.get(tag, tag)
    words = "".join(" " + c.lower() if c.isupper() else c for c in short).strip()
    return words.replace("cost of goods and services sold", "cost of goods sold")


def corrections() -> list[dict]:
    """What earlier drafts got wrong, newest day first."""
    days = {}
    with (DATA_DIR / "corrections.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            days.setdefault(row["on"], []).append(row["text"])
    return [dict(on=long_date(day), texts=days[day]) for day in sorted(days, reverse=True)]


def byline(path: Path | None = None) -> dict | None:
    """The author's name stays in an untracked file until release day."""
    path = path or ROOT / "private" / "byline.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def build_payload(conn: sqlite3.Connection, cache: Path = CACHE_DIR, signed: dict | None = None,
                  author: dict | None = None, notes: dict | None = None) -> dict:
    names = display_names()
    signed = signoffs() if signed is None else signed
    cases = build_cases(conn, cache=cache, signed=signed, notes=reviewer_notes() if notes is None else notes)
    exceptions = exception_rows(conn, names, {(c["eid"], c["fy_end"]): c["id"] for c in cases if c["group"] == "recast"})
    gaps, false_alarms = missed(conn, names)
    ranked, added = conn.execute("SELECT SUM(source = 'POOL'), SUM(source = 'ADDED') FROM issuers").fetchone()
    demo = not conn.execute("SELECT COUNT(*) FROM pool_audit").fetchone()[0]
    totals = counts(conn)
    hero, warning = build_hero(conn, cases), watch(conn, names)
    history = summaries(conn)
    companies_view = companies(conn, names, exceptions, gaps, warning["rows"])
    for company in companies_view:
        company["history"] = [x for x in history.values() if x["ticker"] == company["ticker"]]
        if company["status"] == "small" and len(company["history"]) == len(company["held"]) == 1:
            company["line"] = ("Keep the mixed rate on hold. The newer report uses less precision "
                               "and omits the prior year. Use the single-report figure below for a historical summary.")
            if company["history"][0].get("fee_source"):
                company["line"] = "Keep the mixed rate on hold. Revenue and transaction fees changed by equal amounts in both overlapping years."
    queue = review_queue(conn, names)
    for row in queue:
        summary = history.get((row["ticker"], row["fiscal_year_end"]), {})
        row.update(historical_display_only=summary.get("display",""),
                   historical_source=summary.get("url",""),
                   bank_confirmation=summary.get("bank_source",""), bank_pair_millions=summary.get("amounts",""),
                   correction_confirmation=summary.get("confirmation",""), fee_confirmation=summary.get("fee_source",""))
    from engine.workpapers import annotate
    annotate(conn, queue)
    for kind in ("same", "updated", "absent"):
        totals[f"feed_{kind}"] = str(sum(e["big"] and e["feed"] == kind for e in exceptions))
    return dict(
        as_of=long_date(AS_OF), demo=demo,
        ranked=str(ranked), sample=f"Offline demo with {ranked} companies" if demo else f"{ranked} + {added} added issuers",
        byline=author or byline(), url=os.environ.get("SITE_URL", "").rstrip("/"),
        signoff=dict(done=str(sum(bool(c["signed_on"]) for c in cases)), total=str(len(cases)),
                     complete=all(c["signed_on"] for c in cases), outdated=[c["id"] for c in cases if c["outdated"]],
                     **{name: signed.get(name, {}).get("seal") == human.seal(name, EVAL_DIR) for name in human.FILES}),
        counts=totals, read=statement_check(conn), hero=hero, opening=opening(conn, hero), window=window(conn), field=field(conn, names, gaps),
        watch=warning, early=preview(conn), corrections=corrections(), exceptions=exceptions,
        axis=[dict(y=_place(t / 100), label="0%" if not t else f"{MINUS if t < 0 else '+'}{abs(t)}%") for t in range(-60, 41, 20)],
        desk=desk(conn, names, exceptions), queue=queue, cases=cases, companies=companies_view, history=list(history.values()),
        method=method(conn, gaps, false_alarms), ai=ai_report(EVAL_DIR))


def review_queue(conn: sqlite3.Connection, names: dict) -> list[dict]:
    """Every rate the rule stopped, including the ones it let go again, with both pairs of figures and the reports they came from."""
    reason = {"HOLD": "No annual report prints this rate.", "RELEASE": "Still equals a printed rate to half a basis point. Rounding."}
    rows = conn.execute("""SELECT q.eid, i.ticker, q."end", q.verdict, q.g_same_filing, q.g_overwrite, q.gap_bps, q.paired_val, q.paired_prior_val,
                                  q.last_val, q.prior_last_val, q.paired_accn, q.last_accn, q.prior_last_accn
                           FROM review_queue q JOIN issuers i USING (eid) ORDER BY q.verdict, ABS(q.gap_bps) DESC, i.ticker""").fetchall()
    return [dict(company=names[r[0]], ticker=r[1], sec_id=str(r[0]), fiscal_year_end=r[2], decision=r[3], reason=reason[r[3]],
                 growth_in_report=pct(r[4], 2), growth_from_latest_values=pct(r[5], 2), gap_bps=f"{MINUS if r[6] < 0 else '+'}{abs(r[6]):,.1f}",
                 at_least_one_point="yes" if abs(r[6]) >= 100 else "no",
                 **{k: f"{v:.0f}" for k, v in zip(("revenue_in_report_usd", "prior_revenue_in_report_usd", "latest_revenue_usd", "latest_prior_revenue_usd"), r[7:11])},
                 report=r[11], latest_report=r[12], latest_prior_report=r[13]) for r in rows]


def write_queue(rows: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def render_site(payload: dict, dist_dir: Path | None = None, site_dir: Path | None = None) -> int:
    out, src = dist_dir or DIST_DIR, site_dir or SITE_DIR
    for folder in ("cases", "static"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    (out / "site.json").write_text(text + "\n", encoding="utf-8")
    site = json.loads(text)
    write_queue(site["queue"], out / "review_queue.csv")
    for key in ("alerts", "gaps"):
        if site["early"][key]:
            write_queue(site["early"][key], out / f"early_{key}.csv")
    for source, name in ((DATA_DIR / "source_check.csv", "source_check.csv"), (DATA_DIR / "sec_feed_check.csv", "sec_feed_check.csv"),
                         (EVAL_DIR / "round4" / "brief.txt", "round4_brief.txt"), (EVAL_DIR / "round4" / "registration.json", "round4_registration.json")):
        shutil.copyfile(source, out / name)
    shutil.copytree(src / "static", out / "static", dirs_exist_ok=True)

    env = Environment(loader=FileSystemLoader(str(src / "templates")), autoescape=True, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    pages = [(f"{name}.html", f"{name}.html", dict(root=".", nav=name)) for name in
             ("index", "companies", "ai", "method", "note", "card", "post")]
    pages.append(("cases.html", "cases/index.html", dict(root="..", nav="cases")))
    for i, case in enumerate(site["cases"]):
        pages.append(("case.html", f"cases/{case['id']}.html", dict(
            root="..", nav="cases", case=case, following=site["cases"][(i + 1) % len(site["cases"])])))
    for template, target, context in pages:
        (out / target).write_text(env.get_template(template).render(site=site, **context), encoding="utf-8")
    return len(pages)


def main() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        payload = build_payload(conn)
    print(f"[build_site] {render_site(payload)} pages in {DIST_DIR}")


if __name__ == "__main__":
    main()
