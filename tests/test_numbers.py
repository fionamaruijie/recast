"""The financial results, against amounts read from the filings."""

import sqlite3

import pytest

from engine.build_site import missed
from engine.config import CANDIDATES, ROOT
from engine.pool import corrected_float
from engine.staircase import staircase

COUNTED = "eid NOT IN (SELECT eid FROM anchors WHERE rule = 'FACE')"

# eid, fiscal year end, first and latest revenue ($ millions), latest-value rate, one-filing rate, gap in basis points
RECASTS = {
    "BDX": (10795, "2024-09-30", 20178, 16820, -13.17, 4.16, -1733.43),
    "BAX": (10456, "2022-12-31", 15113, 10057, -17.20, 19.43, -3662.93),
    "JNJ": (200406, "2022-01-02", 93775, 78740, -4.65, 13.55, -1820.57),
    "BAC": (70858, "2023-12-31", 98581, 102769, 8.23, 3.82, 441.07),
    "GPN": (1123360, "2023-12-31", 9654.419, 7379.784, -17.78, 7.56, -2534.27),
}


@pytest.mark.parametrize("name", RECASTS)
def test_recast_years_match_the_filings(demo, name):
    eid, end, first, last, latest, filing, gap = RECASTS[name]
    row = demo.execute("""SELECT first_val / 1e6, last_val / 1e6, g_overwrite * 100, g_same_filing * 100, gap_bps
                          FROM revision JOIN growth USING (eid, start, "end") WHERE eid = ? AND "end" = ?""", (eid, end)).fetchall()
    assert len(row) == 1
    assert row[0][0] == pytest.approx(first, abs=0.001) and row[0][1] == pytest.approx(last, abs=0.001)
    assert row[0][2] == pytest.approx(latest, abs=0.005) and row[0][3] == pytest.approx(filing, abs=0.005)
    assert row[0][4] == pytest.approx(gap, abs=0.01)


def test_a_filing_must_prove_its_own_revenue_line(demo):
    status = dict(demo.execute("SELECT eid, status FROM anchors WHERE eid IN (36270) AND fy_end = '2025-12-31'"))
    assert status == {36270: "MISMATCH"}  # M&T tags only fees as revenue
    assert not demo.execute("SELECT 1 FROM growth WHERE eid = 36270 AND \"end\" = '2025-12-31'").fetchall()
    right = demo.execute("SELECT val / 1e6, tag FROM anchors WHERE eid = 2012383 AND fy_end = '2024-12-31'").fetchall()
    assert right == [(20407.0, "RevenueFromContractWithCustomerExcludingAssessedTax")]  # not the 12,794 tagged Revenues


def test_blackrock_joins_across_two_registrants(demo):
    years = [r[0] for r in demo.execute(
        "SELECT SUBSTR(\"end\", 1, 4) FROM revision WHERE eid = 2012383 AND \"end\" >= '2020' ORDER BY \"end\"")]
    assert years == ["2020", "2021", "2022", "2023", "2024", "2025"]


def test_a_changed_tag_is_not_a_changed_number(demo):
    row = demo.execute("""SELECT first_val / 1e6, last_val / 1e6, tag_switch FROM revision
                          WHERE eid = 100885 AND "end" = '2020-12-31'""").fetchone()
    assert row == (19533.0, 19533.0, 1)
    trimble = demo.execute("""SELECT first_val, last_val, gap_bps, never_reported FROM revision JOIN growth USING (eid, start, "end")
                              WHERE eid = 864749 AND "end" = '2021-01-01'""").fetchall()
    assert trimble == [(3147700000, 3147700000, 0, 0)]


def test_one_row_per_company_and_year_and_no_conflicts(demo):
    assert not demo.execute('SELECT 1 FROM growth GROUP BY eid, "end" HAVING COUNT(*) > 1').fetchall()
    assert not demo.execute('SELECT 1 FROM exceptions GROUP BY eid, "end" HAVING COUNT(*) > 1').fetchall()
    assert not demo.execute("""SELECT 1 FROM facts f JOIN anchors a USING (eid, accn, tag)
                               WHERE a.status = 'VERIFIED' AND f.days BETWEEN 350 AND 380
                               GROUP BY f.eid, f.accn, f.start, f."end" HAVING COUNT(DISTINCT f.val) > 1""").fetchall()


def test_short_periods_never_count_as_a_year(demo):
    tagged = demo.execute("SELECT COUNT(*) FROM facts WHERE eid = 2011641 AND form = '10-KT' AND days = 153").fetchone()[0]
    quarters = demo.execute("SELECT COUNT(*) FROM facts WHERE eid = 1045609 AND form = '10-K' AND days BETWEEN 89 AND 93").fetchone()[0]
    assert tagged >= 1 and quarters >= 4  # they are in the data
    assert not demo.execute("SELECT 1 FROM v WHERE julianday(\"end\") - julianday(start) + 1 NOT BETWEEN 350 AND 380").fetchall()


def test_units_error_in_public_float():
    assert corrected_float(6_792e9, 1.8e9) == (6.792e9, 1)
    assert corrected_float(299e9, 13.4e9) == (299e9, 0)
    assert corrected_float(40e9, 1e9) == (40e9, 0)  # the limit itself is allowed


def test_the_error_always_sits_in_the_oldest_year_of_a_newer_filing(demo):
    rows = demo.execute("""SELECT e.last_filed > e.prior_last_filed,
                                  e.start = (SELECT MIN(start) FROM v WHERE v.eid = e.eid AND v.accn = e.last_accn)
                           FROM exceptions e""").fetchall()
    assert rows and set(rows) == {(1, 1)}


def test_the_hold_rule_catches_every_exception(demo):
    missed = demo.execute("""SELECT eid, "end" FROM exceptions EXCEPT SELECT eid, "end" FROM hold_rule""").fetchall()
    assert missed == []


def test_nothing_unsupported_is_ever_published(demo, full):
    for conn in (demo, full):
        assert conn.execute("SELECT COUNT(*) FROM decision d JOIN growth g USING (eid, start, \"end\") WHERE g.never_reported AND d.verdict <> 'HOLD'").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM decision").fetchone() == conn.execute("SELECT COUNT(*) FROM growth").fetchone()


def test_the_rule_needs_the_old_value(full):
    """Knowing which filing each half came from is not enough. Without "it changed" the rule would hold most of the table."""
    n, = full.execute(f"""SELECT COUNT(*) FROM growth g
        JOIN revision a ON a.eid = g.eid AND a.start = g.start AND a."end" = g."end"
        JOIN revision b ON b.eid = g.eid AND b.start = g.prior_start AND b."end" = g.prior_end
        WHERE a.last_filed > b.last_filed AND g.{COUNTED}""").fetchone()
    assert n == 1783


def test_companies_only_the_looser_test_finds(full):
    """The proof step costs some real cases. They are named on the page, so 47 is stated as a minimum."""
    names = {i: str(i) for i, in full.execute("SELECT eid FROM issuers")}
    real, false_alarms = missed(full, names)
    assert {g["ticker"] for g in real} == {"AFL", "BALL", "CSL", "DUK", "EXC", "HON", "MKL"} and len(real) == 8
    assert false_alarms == ["1020569"]  # Iron Mountain
    honeywell = next(g for g in real if g["ticker"] == "HON")
    assert (honeywell["end"], honeywell["filing"], honeywell["latest"]) == ("2023-12-31", "+3.4%", "\u22126.9%")


def test_a_hold_that_is_not_an_exception_is_too_small_to_matter(full):
    n, worst = full.execute(f"SELECT COUNT(*), MAX(ABS(gap_bps)) FROM hold_rule WHERE NOT never_reported AND {COUNTED}").fetchone()
    assert n == 23 and worst < 0.5


def test_a_tag_on_a_year_that_went_up_is_not_the_reason(full):
    """Citigroup shows discontinued operations for 2019, and its 2019 revenue was raised. A sale cannot do that."""
    tagged = full.execute("SELECT SUM(discontinued_tag), SUM(lead = 'DISCONTINUED_OPERATIONS') FROM exceptions WHERE material").fetchone()
    odd = full.execute("""SELECT i.ticker, e.last_val > e.paired_val FROM exceptions e JOIN issuers i USING (eid)
                          WHERE material AND discontinued_tag AND lead = 'OTHER_CHANGE'""").fetchall()
    assert tagged == (44, 43) and odd == [("C", 1)]


# Two rules on made-up companies, small enough to work out on paper. Amounts are in $ millions.

def paper(facts=(), reports=(), gone=()):
    """A database that holds only these rows. facts: (company, form, filed, start, end, amount)."""
    conn = sqlite3.connect(":memory:")
    conn.executescript((ROOT / "sql" / "schema.sql").read_text())
    for eid, form, filed, start, end, amount in facts:
        days = conn.execute("SELECT julianday(?) - julianday(?) + 1", (end, start)).fetchone()[0]
        conn.execute("INSERT INTO facts VALUES (?, ?, 'Revenues', ?, ?, ?, ?, ?, ?, ?)", (eid, eid, start, end, days, amount * 1e6, filed, form, filed))
        conn.execute("INSERT INTO period_anchors VALUES (?, ?, ?, ?, 'Revenues', 'VERIFIED')", (eid, filed, start, end))
    conn.executemany("INSERT INTO anchors VALUES (?, ?, '10-K', ?, ?, 'Revenues', NULL, 'VERIFIED', 'ARITH', NULL)", [(eid, filed, filed, end) for eid, filed, end in reports])
    conn.executemany("INSERT INTO discontinued VALUES (?, ?, ?, ?)", gone)
    for name in ("reconcile.sql", "quarters.sql"):
        conn.executescript((ROOT / "sql" / name).read_text())
    return conn


def test_a_sale_has_to_take_revenue_with_it():
    """Both companies show discontinued operations for 2024. Only the first one's revenue fell when the year was printed again."""
    year = lambda y: (f"{y}-01-01", f"{y}-12-31")
    facts = [(eid, "10-K", filed, *year(y), amount) for eid, again in ((1, 700), (2, 1100)) for filed, y, amount in (
        ("2026-02-01", 2025, 1200), ("2026-02-01", 2024, 1000), ("2026-02-01", 2023, 900),
        ("2027-02-01", 2026, 1300), ("2027-02-01", 2025, 1200), ("2027-02-01", 2024, again))]
    reports = [(eid, filed, end) for eid in (1, 2) for filed, end in (("2026-02-01", "2025-12-31"), ("2027-02-01", "2026-12-31"))]
    conn = paper(facts, reports, gone=[(eid, "2027-02-01", *year(2024)) for eid in (1, 2)])
    rows = conn.execute("SELECT eid, ROUND(g_overwrite, 4), ROUND(g_same_filing, 4), lead FROM exceptions ORDER BY eid").fetchall()
    assert rows == [(1, round(700 / 900 - 1, 4), round(1000 / 900 - 1, 4), "DISCONTINUED_OPERATIONS"), (2, round(1100 / 900 - 1, 4), round(1000 / 900 - 1, 4), "OTHER_CHANGE")]


@pytest.mark.parametrize("quarters, nine_months, broken", [
    ((100, 100, 60), 180, 1),              # the first two quarters still hold the business that left, 80 too much
    ((100, 100, 100), 301, 0),             # rounding, under $2 million
    ((10000, 10000, 10000), 29990, 0),     # 10 on 30 billion, under 0.05%
    ((10000, 10000, 10000), 29980, 1),     # 20 is over it
])
def test_quarters_that_stop_adding_up(quarters, nine_months, broken):
    dates = [("2026-01-01", "2026-03-31", "2026-04-30"), ("2026-04-01", "2026-06-30", "2026-07-30"), ("2026-07-01", "2026-09-30", "2026-10-30")]
    facts = [(1, "10-Q", filed, start, end, amount) for (start, end, filed), amount in zip(dates, quarters)]
    conn = paper([*facts, (1, "10-Q", "2026-10-30", "2026-01-01", "2026-09-30", nine_months)], reports=[(1, "2026-02-01", "2025-12-31")])
    assert conn.execute("SELECT off_by / 1e6, broken FROM quarter_check").fetchall() == [(sum(quarters) - nine_months, broken)]


# The warning that comes first

def test_three_quarters_against_nine_months(full):
    one = lambda sql: full.execute(sql).fetchone()
    assert one("SELECT COUNT(*), SUM(broken), SUM(off_by = 0), COUNT(DISTINCT eid) FROM quarter_check") == (2059, 36, 1908, 381)
    assert not full.execute('SELECT 1 FROM quarter_check GROUP BY eid, "end" HAVING COUNT(*) > 1').fetchall()
    bd = one("""SELECT q1 / 1e6, q2 / 1e6, q3 / 1e6, nine_months / 1e6, off_by / 1e6, filed FROM quarter_check WHERE eid = 10795 AND "end" = '2026-06-30'""")
    assert bd == (5252, 4714, 4983, 14183, 766, "2026-08-06")


def test_every_warning_with_a_report_was_right(full):
    one = lambda sql: full.execute(sql).fetchone()
    assert one("SELECT COUNT(*), SUM(error_followed) FROM early_warning WHERE broken AND report_proven") == (31, 31)
    assert one("SELECT COUNT(*), SUM(error_followed) FROM early_warning WHERE NOT broken AND report_proven") == (1675, 18)
    waiting = full.execute("SELECT i.ticker FROM early_warning JOIN issuers i USING (eid) WHERE broken AND report_accn IS NULL ORDER BY 1").fetchall()
    assert waiting == [("APTV",), ("HIG",), ("HON",), ("IFF",)]
    late = one("SELECT MIN(julianday(report_filed) - julianday(filed)) FROM early_warning WHERE broken AND report_proven")
    assert late[0] >= 90  # every one came at least three months ahead


def test_first_lead_separates_a_sale_from_an_accounting_change(demo):
    leads = {(eid, end[:4]): lead for eid, end, lead in demo.execute('SELECT eid, "end", lead FROM exceptions WHERE material')}
    assert leads[10795, "2024"] == leads[10456, "2022"] == leads[200406, "2022"] == "DISCONTINUED_OPERATIONS"
    assert leads[70858, "2023"] == "OTHER_CHANGE"  # Bank of America sold nothing


def test_the_sec_feed_returns_the_same_two_becton_dickinson_figures(demo):
    rows = demo.execute("""SELECT "end", val / 1e6, accn FROM sec_latest WHERE eid = 10795 AND tag = 'Revenues'
                           AND "end" IN ('2023-09-30', '2024-09-30') ORDER BY 1""").fetchall()
    assert rows == [("2023-09-30", 19372.0, "0000010795-25-000099"), ("2024-09-30", 16820.0, "0000010795-26-000039")]
    assert demo.execute("SELECT sec_api_match FROM exceptions WHERE eid = 10795 AND \"end\" = '2024-09-30'").fetchone() == (1,)


def test_replication_uses_the_same_revenue_tags():
    sql = (ROOT / "sql" / "replicate.sql").read_text()
    assert all(f"'{tag}'" in sql for tag in CANDIDATES)
    assert sql.split("tag IN (")[1].split(")")[0].count("'") == 2 * len(CANDIDATES)


def test_staircase_agrees_with_the_tables(demo):
    stairs = staircase(demo, 10795)
    at = [y["end"] for y in stairs["years"]].index("2024-09-30")
    column = [f["cells"][at]["val"] for f in stairs["filings"] if f["cells"][at]]
    assert column == ["20,178", "20,178", "16,820"]
    assert stairs["latest"][at]["val"] == "16,820" and stairs["latest"][at - 1]["val"] == "19,372"
    assert stairs["latest"][at]["ink"] == "b" and stairs["latest"][at - 1]["ink"] == "a"
    assert stairs["growth"][at] == {"latest": "−13.2%", "filing": "+4.2%", "state": "broken", "rows": [6, 5], "pair": 5}
    assert [g["state"] for i, g in enumerate(stairs["growth"]) if g and i > at] == ["ok", "ok"]


def test_every_figure_points_back_at_the_filing_it_came_from(full):
    """The page lights up the source cells of a rate. Those rows have to be the filings SQL used."""
    checked = 0
    for (eid,) in full.execute("SELECT DISTINCT eid FROM growth").fetchall():
        stairs = staircase(full, eid)
        ends, accn = [y["end"] for y in stairs["years"]], [f["accn"] for f in stairs["filings"]]
        last = dict(full.execute('SELECT "end", last_accn FROM revision WHERE eid = ?', (eid,)))
        pair = dict(full.execute('SELECT "end", same_filing_accn FROM growth WHERE eid = ?', (eid,)))
        assert [accn[c["row"]] for c in stairs["latest"]] == [last[e] for e in ends], eid
        for i, g in enumerate(stairs["growth"]):
            if g:
                assert [accn[r] for r in g["rows"]] == [last[ends[i]], last[ends[i - 1]]] and accn[g["pair"]] == pair[ends[i]], (eid, ends[i])
                checked += 1
    assert checked > 2500


def test_netapp_two_start_dates_stay_one_year(demo):
    ends = [y["end"] for y in staircase(demo, 1002047)["years"]]
    assert ends.count("2021-04-30") == 1
    starts = {r[0] for r in demo.execute("SELECT start FROM v WHERE eid = 1002047 AND \"end\" = '2021-04-30'")}
    assert starts == {"2020-04-25", "2020-05-01"}


@pytest.mark.parametrize("old,new", [
    ("ORDER BY filed DESC, accn DESC) AS rn_last", "ORDER BY filed, accn) AS rn_last"),
    ("cur.last_val / pri.last_val - 1                        AS g_overwrite", "cur.first_val / pri.last_val - 1 AS g_overwrite"),
    ("BETWEEN 1 AND 8", "BETWEEN 360 AND 380"),
    ("WHERE a.status = 'VERIFIED' AND f.days BETWEEN 350 AND 380", "WHERE a.status = 'VERIFIED' AND f.days > 0"),
])
def test_a_broken_query_would_be_noticed(demo, old, new):
    """Damage the SQL on purpose. If the headline case still came out right, the tests above would prove nothing."""
    sql = (ROOT / "sql" / "reconcile.sql").read_text()
    assert old in sql
    copy = sqlite3.connect(":memory:")
    demo.backup(copy)
    copy.executescript(sql.replace(old, new))
    rows = copy.execute("SELECT ROUND(g_overwrite * 100, 2) FROM growth WHERE eid = 10795 AND \"end\" = '2024-09-30'").fetchall()
    short = copy.execute('SELECT COUNT(*) FROM v WHERE julianday("end") - julianday(start) < 349').fetchone()[0]
    copy.close()
    assert rows != [(-13.17,)] or short


# The same counts on the eighteen companies kept in the repository, so a copy without the SEC cache still notices broken SQL.
def test_demo_counts(demo):
    one = lambda sql: demo.execute(sql).fetchone()
    assert one(f"SELECT COUNT(*), SUM(status = 'VERIFIED') FROM anchors WHERE {COUNTED}") == (99, 90)
    assert one(f"SELECT COUNT(*), COUNT(DISTINCT eid) FROM growth WHERE {COUNTED}") == (101, 15)
    assert one(f"SELECT COUNT(*), SUM(never_reported), SUM(ABS(gap_bps) >= 100) FROM hold_rule WHERE {COUNTED}") == (10, 9, 8)
    assert one("SELECT COUNT(*), SUM(material), SUM(sec_api_match), SUM(lead = 'DISCONTINUED_OPERATIONS') FROM exceptions") == (9, 8, 8, 6)
    assert one("SELECT COUNT(*), SUM(pairs), SUM(material_pairs) FROM replication") == (18, 123, 11)  # NetApp prints two start dates for fiscal 2021, so 2022 has two pairs and counts once


def test_the_stored_results_are_what_the_sql_gives_today(full):
    """Change a query, forget to rebuild, and the pages would go on showing the old answer."""
    copy = sqlite3.connect(":memory:")
    full.backup(copy)
    for name in ("reconcile.sql", "quarters.sql", "replicate.sql"):
        copy.executescript((ROOT / "sql" / name).read_text())
    for table in ("revision", "growth", "decision", "exceptions", "quarter_check", "early_warning", "replication", "replication_errors"):
        now, then = (sorted(conn.execute(f"SELECT * FROM {table}"), key=repr) for conn in (copy, full))
        assert now == then, f"{table} has changed. Run make all."
    copy.close()


# The study snapshot, December 25, 2026. A change here means the results changed, so it has to be explained.
def test_full_sample_counts(full):
    one = lambda sql: full.execute(sql).fetchone()
    assert one("SELECT COUNT(*) FROM issuers") == (503,)
    assert one(f"SELECT COUNT(*), SUM(status = 'VERIFIED') FROM anchors WHERE {COUNTED}") == (3029, 2216)
    assert one(f"SELECT COUNT(*), COUNT(DISTINCT eid) FROM growth WHERE {COUNTED}") == (2549, 383)
    assert one("SELECT COUNT(*), COUNT(DISTINCT eid) FROM exceptions") == (75, 65)
    assert one("SELECT COUNT(*), COUNT(DISTINCT eid) FROM exceptions WHERE material") == (50, 47)
    assert one("SELECT COUNT(*), COUNT(DISTINCT eid), SUM(g_overwrite < 0) FROM exceptions WHERE material AND sign_flip") == (26, 25, 25)
    assert one("SELECT SUM(sec_api_match), SUM(lead = 'DISCONTINUED_OPERATIONS') FROM exceptions WHERE material") == (45, 43)  # 45 marked, 44 returned live
    assert one(f"SELECT COUNT(*), SUM(never_reported), SUM(ABS(gap_bps) >= 100) FROM hold_rule WHERE {COUNTED}") == (98, 75, 50)


def test_the_result_does_not_depend_on_the_proof_step(full):
    groups = dict((bool(k), v) for k, *v in full.execute(
        f"""SELECT eid IN (SELECT eid FROM growth), COUNT(*), SUM(material_pairs > 0) FROM replication WHERE {COUNTED} GROUP BY 1"""))
    assert groups == {True: [383, 55], False: [114, 13]}
    assert full.execute(f"SELECT SUM(pairs) FROM replication WHERE {COUNTED} AND eid IN (SELECT eid FROM growth)").fetchone() == (2641,)
    assert full.execute(f"SELECT COUNT(*) FROM issuers WHERE {COUNTED} AND eid NOT IN (SELECT eid FROM growth)").fetchone() == (118,)
