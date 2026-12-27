"""The admission rules, on invented filings: which revenue line counts, which company file, which successor."""

from datetime import date
from io import StringIO
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

import pytest

from engine.anchor import comparative_tag, decide, load_face_anchors, run_arithmetic_anchors
from engine.config import ROOT
from engine.load import extract_issuer_facts
from engine.pool import load_lineage, successor_exception


def database():
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "sql/schema.sql").read_text())
    return db


def fact(db, eid, accn, start, end, filed, millions, tag="Revenues", form="10-K"):
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    db.execute("INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,?,?)",
               (eid, eid, tag, start, end, days, millions * 1e6, accn, form, filed))


def test_equal_tags_must_be_proved_again_when_they_diverge():
    own = decide({"Revenues": 100e6, "SalesRevenueNet": 100e6, "GrossProfit": 40e6, "CostOfRevenue": 60e6})
    assert set(own.tags) == {"Revenues", "SalesRevenueNet"}
    comparative = {"Revenues": 94e6, "SalesRevenueNet": 90e6}
    assert comparative_tag(own, comparative) == (None, "AMBIGUOUS")
    comparative.update(GrossProfit=40e6, CostOfRevenue=50e6)
    assert comparative_tag(own, comparative) == ("SalesRevenueNet", "VERIFIED")
    comparative.update(Revenues=91e6)
    assert comparative_tag(own, comparative) == (None, "DUAL_BASIS")
    single = decide({"Revenues": 100e6, "GrossProfit": 40e6, "CostOfRevenue": 60e6})
    assert comparative_tag(single, {"Revenues": 90e6}) == ("Revenues", "CARRIED")
    assert comparative_tag(single, {"Revenues": 90e6, "GrossProfit": 60e6, "CostOfRevenue": 60e6}) == (None, "MISMATCH")


def test_tolerance_is_recorded_and_a_hand_match_needs_exact_dollars():
    db = database()
    for eid, residual in [(1, 1), (2, 76)]:
        for tag, value in [("Revenues", 195929), ("CostOfGoodsAndServicesSold", 170684),
                           ("SellingGeneralAndAdministrativeExpense", 18461), ("OperatingIncomeLoss", 6784 - residual)]:
            fact(db, eid, "K", "2020-08-31", "2021-08-29", "2021-10-06", value, tag, "10-K")
    run_arithmetic_anchors(db)
    assert db.execute("SELECT closure, residual_usd FROM annual_proofs ORDER BY eid").fetchall() == [("EXACT", 1e6), ("TOLERANCE", 76e6)]
    csv = "eid,accn,tag,value_usd,checked_by\n2,K,Revenues,195929000001,statement_match\n"
    with patch.object(Path, "open", return_value=StringIO(csv)), pytest.raises(ValueError, match="value mismatch"):
        load_face_anchors(db)


def test_company_file_must_match_the_company_and_the_cutoff_date():
    path = ROOT / "tests/fixtures/companyfacts/missing.json"
    with pytest.raises(FileNotFoundError):
        extract_issuer_facts(1, 1, path)
    rows = [{"start": "2025-01-01", "end": "2025-12-31", "filed": day, "form": "10-K", "val": 10, "accn": "K"}
            for day in ("2026-12-25", "2026-12-26")]
    payload = {"cik": "0000000001", "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}
    with patch.object(Path, "read_text", return_value=json.dumps(payload)):
        with pytest.raises(ValueError, match="CIK mismatch"):
            extract_issuer_facts(1, 2, path)
        assert [row[-1] for row in extract_issuer_facts(1, 1, path)] == ["2026-12-25"]


def test_a_successor_company_needs_the_registered_document_within_120_days():
    _, by_new, _ = load_lineage()
    row = by_new[2134688]
    sub = {"cik": "0002134688", "tickers": [], "filings": {"recent": {
        "form": ["8-K12B"], "filingDate": ["2026-12-16"], "accessionNumber": ["0001104659-26-137625"],
        "primaryDocument": ["tm2631345d27_8k12b.htm"]}}}
    today = date(2026, 12, 25)
    assert successor_exception(row, sub, today)
    assert not successor_exception(row, sub, date(2027, 4, 15))
    assert not successor_exception(dict(row, evidence_url=""), sub, today)
    assert not successor_exception(dict(row, evidence_url=row["evidence_url"] + "x"), sub, today)
    assert not successor_exception(row, dict(sub, cik="96021"), today)
    sub["filings"]["recent"]["form"] = ["8-K"]
    assert not successor_exception(row, sub, today)
