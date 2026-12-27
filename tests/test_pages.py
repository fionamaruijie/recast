"""Reading a figure off an SEC page: the right row, the right column, the right unit, the right sign, and nothing else."""

import json

import pytest

from engine import recheck
from engine.config import CACHE_DIR, DATA_DIR
from engine.pages import disagreement, dollars, ledger, note_path, read
from engine.rebuild import FIXTURES, pages_needed

# The report an outside review used to fool the first version: wrong line, wrong year and wrong sign, and it passed.
FOOLED = """<table class="report">
<tr><th colspan="1" rowspan="2">Consolidated Statements of Income - USD ($) $ in Millions</th><th colspan="2">12 Months Ended</th></tr>
<tr><th>Dec. 31, 2024</th><th>Dec. 31, 2023</th></tr>
<tr><td>Sales commissions</td><td>920</td><td>(16,820)</td></tr></table>"""
ENTRY = dict(ticker="X", fiscal_year_end="2024-12-31", amount="revenue", row="Revenues", under="", unit="$ in Millions",
             column="12 Months Ended / Dec. 31, 2024", printed_as="16,820", usd="16820000000")


def statement(cell_2024: str, cell_2023: str, unit: str = "$ in Millions", months: str = "12 Months Ended") -> str:
    return f"""<table><tr><th colspan="2" rowspan="2">Income - USD ($) shares in Thousands, {unit}</th><th colspan="2">{months}</th></tr>
    <tr><th>Dec. 31, 2024</th><th>Dec. 31, 2023</th></tr>
    <tr><td>Revenues</td><td><sup>[1]</sup></td><td>{cell_2024}</td><td>{cell_2023}</td></tr>
    <tr><td>Europe [Member]</td><td></td><td></td><td></td></tr><tr><td>Revenues</td><td></td><td>1</td><td>2</td></tr></table>"""


def test_a_wrong_line_a_wrong_year_and_a_wrong_sign_are_all_caught():
    assert "No figure in the row" in disagreement(ENTRY, FOOLED)
    assert "the page prints 920" in disagreement(ENTRY | {"row": "Sales commissions"}, FOOLED)
    assert disagreement(ENTRY | {"row": "Sales commissions", "column": "12 Months Ended / Dec. 31, 2023"}, FOOLED)  # (16,820) is not 16,820
    assert disagreement(ENTRY, statement("$ 16,820", "$ 19,372")).endswith("the ledger says 16,820")  # printed with a dollar sign
    good = ENTRY | {"printed_as": "$16,820"}
    assert disagreement(good, statement("$ 16,820", "$ 19,372")) == ""
    for page in (statement("$ 19,372", "$ 16,820"), statement("$ 16,820", "$ 19,372", "$ in Thousands"), statement("$ (16,820)", "$ 19,372"),
                 statement("$ 16,820", "$ 19,372", months="9 Months Ended"), statement("$ 16,821", "$ 19,372")):
        assert disagreement(good, page), page


def test_units_and_signs():
    assert read(statement("$ 5", "6"), "Revenues", ["12 Months Ended", "Dec. 31, 2023"]) == ("6", 1_000_000)
    assert read(statement("5", "6", "$ in Thousands"), "Revenues", ["Dec. 31, 2024"]) == ("5", 1_000)
    assert read(statement("33,009,000,000", "6", ""), "Revenues", ["Dec. 31, 2024"]) == ("33,009,000,000", 1)
    assert (dollars("(78,984)", 1_000), dollars("$2,451.9", 1_000_000), dollars("—", 1)) == (-78_984_000, 2_451_900_000, 0)


def test_a_repeated_row_is_read_where_its_heading_says():
    page = statement("10", "11")
    assert read(page, "Revenues", ["Dec. 31, 2023"])[0] == "11"
    assert read(page, "Revenues", ["Dec. 31, 2023"], under="Europe [Member]")[0] == "2"
    with pytest.raises(ValueError, match="No figure"):
        read(page, "Revenues", ["Dec. 31, 2023"], under="Asia [Member]")


def test_every_figure_quoted_from_a_note_is_where_the_ledger_says():
    """The notes behind the cases are kept here as trimmed pages, so this runs without the SEC cache."""
    entries = [e for e in ledger() if e["used_in"].startswith("case ")]
    assert len(entries) == 59 and [disagreement(e, note_path(e["page"], FIXTURES).read_text(encoding="utf-8")) for e in entries] == [""] * 59


@pytest.mark.parametrize("change", [{"printed_as": "$3,296", "usd": "3296000000"}, {"column": "2025"}, {"usd": "3358000"}, {"usd": "-3358000000"}, {"row": "Cost of products sold"}])
def test_moving_one_figure_in_the_bd_note_is_noticed(change):
    entry = next(e for e in ledger() if (e["used_in"], e["amount"]) == ("case bdx", "removed"))
    page = note_path(entry["page"], FIXTURES).read_text(encoding="utf-8")
    assert disagreement(entry, page) == "" and disagreement(entry | change, page)


def test_the_ledger_is_complete_and_adds_up():
    entries = ledger()
    kinds = {k: sum(e["used_in"].startswith(k) for e in entries) for k in ("error", "looser test", "matched to the page", "case ", "watch list")}
    assert kinds == {"error": 150, "looser test": 24, "matched to the page": 7, "case ": 59, "watch list": 24} and sum(kinds.values()) == len(entries)
    for e in entries:
        unit = 1 if e["unit"] == "USD ($)" else 1_000 if "housand" in e["unit"] else 1_000_000
        assert dollars(e["printed_as"], unit) == float(e["usd"]), e
        assert e["accession"].replace("-", "") in e["page"]
        if e["used_in"] in ("error", "looser test", "matched to the page"):
            assert e["column"].startswith("12 Months Ended / ") and not e["under"], e


@pytest.mark.skipif(not (CACHE_DIR / "notes").exists(), reason="full SEC pages are only in the local cache")
def test_the_same_holds_on_the_full_sec_pages():
    checked = [disagreement(e, note_path(e["page"]).read_text(encoding="utf-8")) for e in ledger() if note_path(e["page"]).exists()]
    assert len(checked) >= 16 and set(checked) == {""}


def test_a_recheck_downloads_every_page_again(tmp_path, monkeypatch):
    """Two runs, two sets of downloads. A copy from last time must never answer for the live page."""
    calls, page = [], statement("$ 16,820", "$ 19,372")

    def download(jobs, fresh=False):
        assert fresh
        for url, path in jobs:
            calls.append(url)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(page, encoding="utf-8")

    monkeypatch.setattr(recheck, "fetch_batch", download)
    monkeypatch.setattr(recheck, "LIVE", tmp_path)
    entry = ENTRY | {"printed_as": "$16,820", "page": "https://www.sec.gov/Archives/edgar/data/1/000000000124000001/R4.htm"}
    assert recheck.statements([entry]) == [] and recheck.statements([entry]) == [] and len(calls) == 2
    page = statement("$ 16,000", "$ 19,372")
    assert len(recheck.statements([entry])) == 1


def test_the_download_list_covers_everything_read_offline():
    needed = pages_needed()
    questions = map(json.loads, (DATA_DIR.parent / "eval" / "items.jsonl").read_text(encoding="utf-8").splitlines())
    assert {i["excerpt_url"] for i in questions if i["kind"] == "real"} <= set(needed)
    assert {e["page"] for e in ledger() if e["used_in"].startswith("case ")} <= set(needed) and all(url.endswith(".htm") for url in needed)
