"""The worked cases: figures come from the filings, amounts tie or stay open, and nobody signs by accident."""

import csv
import json
import re

import pytest

from engine import cli, sign
from engine.build_site import build_payload, display_names, judge, verdict
from engine.cases import build_cases, quoted, reviewer_notes, signoffs
from engine.config import DATA_DIR, EVAL_DIR
from engine.pages import ledger, note_path
from engine.rebuild import FIXTURES
from engine.staircase import millions
from eval import human

IDS = ["bdx", "bax", "jnj", "bac", "gpn", "ge", "scope", "ntap", "adm", "edge"]


@pytest.fixture(scope="module")
def cases(demo):
    return {c["id"]: c for c in build_cases(demo, cache=FIXTURES, signed={})}


def signature(cases: dict, *ids: str, on: str = "2027-01-04") -> dict:
    return {i: dict(on=on, by="RM", seal=cases[i]["seal"]) for i in ids}


def evidence() -> dict:
    return json.loads((DATA_DIR / "case_evidence.json").read_text(encoding="utf-8"))


def test_every_quote_is_read_off_its_page(cases):
    assert list(cases) == IDS and all(c["quote"]["ok"] for c in cases.values())
    assert cases["bdx"]["quote"]["rows"] == [["Revenues", "1,039", "3,296", "3,358"]] and cases["bdx"]["quote"]["columns"][1:] == ["2026", "2025", "2024"]
    assert cases["bax"]["quote"]["rows"][2] == ["Total", "4,513", "4,922", "5,056"] and cases["ge"]["quote"]["rows"] == [["Total revenue", "29,645", "18,457", "48,102"]]


def test_no_figure_is_typed_into_the_evidence_file():
    """It names rows and columns. The amounts are read from the page each time, so they cannot sit in the wrong year."""
    for key, proof in evidence().items():
        assert all(set(row) <= {"label", "row", "heading"} for row in proof.get("rows", [])), key


def test_swapping_two_years_on_the_page_breaks_the_case(demo, tmp_path):
    """The experiment that passed 136 tests before: 3,296 and 3,358 trade places in the Becton Dickinson note."""
    proof = evidence()["bdx"]
    source, target = note_path(proof["url"], FIXTURES), note_path(proof["url"], tmp_path)
    target.parent.mkdir(parents=True)
    page = source.read_text(encoding="utf-8")
    target.write_text(page.replace("3,296", "@").replace("3,358", "3,296").replace("@", "3,358"), encoding="utf-8")
    assert quoted(proof, FIXTURES)["rows"][0][1:] == ["1,039", "3,296", "3,358"] and quoted(proof, tmp_path)["rows"][0][1:] == ["1,039", "3,358", "3,296"]
    assert not quoted(proof, tmp_path / "nothing")["ok"]


def test_a_signature_stops_counting_when_the_data_changes(cases, demo, monkeypatch):
    signed = signature(cases, "bdx")
    before = next(c for c in build_cases(demo, cache=FIXTURES, signed=signed) if c["id"] == "bdx")
    assert (before["status"], before["signed_on"], before["outdated"]) == ("signed", "Jan 4, 2027", False)
    real = quoted
    monkeypatch.setattr("engine.cases.quoted", lambda proof, cache: (lambda q: q | dict(rows=[[r[0], *reversed(r[1:])] for r in q["rows"]]))(real(proof, cache)))
    after = next(c for c in build_cases(demo, cache=FIXTURES, signed=signed) if c["id"] == "bdx")
    assert (after["status"], after["signed_on"], after["outdated"]) == ("ready", None, True)


def test_what_ties_and_what_does_not(cases):
    assert {k for k, c in cases.items() if c["ties"]} == {"bdx", "bax", "jnj", "bac"}
    last = {k: cases[k]["tie"][-1]["value"] for k in ("bdx", "bax", "jnj", "gpn", "ge")}
    assert last == {"bdx": "0", "bax": "0", "jnj": "0", "gpn": "38.5", "ge": "686"}
    assert cases["gpn"]["status"] == cases["ge"]["status"] == "open"


def test_where_the_global_payments_difference_sits(cases):
    """Both segment tables add up to both totals, so the drop is known to the dollar. The note is higher by the same 38.5."""
    rows = {r[0]: r[1:] for r in cases["gpn"]["bridge"]["rows"]}
    assert rows["Total revenue"] == ["9,654.4", "7,379.8", "−2,274.6"] and rows["Sales between segments, taken out"] == ["−79.0", "−0.9", "78.1"]
    assert [row[3] for row in cases["gpn"]["bridge"]["rows"]] == ["46.1", "−2,398.9", "0.0", "78.1", "−2,274.6"]
    assert "Global Payments does not say so" in cases["gpn"]["open"] and "not confirmed" in cases["gpn"]["state"]


def test_most_of_the_ge_difference_has_a_source(cases):
    assert [r[1] for r in cases["ge"]["bridge"]["rows"]] == ["48,102", "47,416", "686", "660", "26"]
    assert [p["index"] for p in cases["ge"]["paths"]] == ["124.812", "120.679", "62.597"]
    assert all(f"${v} million" in cases["ge"]["summary"] for v in ("76,555", "58,100", "29,139")) and "grew 25%, grew 21% or shrank 37%" in cases["ge"]["summary"]


def test_the_minute_the_old_figure_stopped_being_the_latest(cases):
    assert cases["bdx"]["moment"] == dict(at="Nov 24, 2026, 4:16 p.m. ET", old="20,178", new="16,820")
    assert (cases["bax"]["moment"]["old"], cases["bax"]["moment"]["new"]) == ("14,506", "10,057")  # the second of two changes
    assert cases["bac"]["moment"]["at"] == "Feb 25, 2026, 5:01 p.m. ET"


def test_comparable_rate_and_the_two_years_that_prove_it(cases):
    result = cases["bdx"]["like_for_like"]
    assert result["raw"] == pytest.approx(16820 / (19372 - 1888 - 1509) - 1, abs=1e-12) and (result["rate"], result["exact"]) == ("+5.3%", "+5.29%")
    assert [r[-2:] for r in result["checks"]] == [["16,820", "16,820"], ["18,544", "18,544"]]


def test_a_single_dollar_breaks_the_becton_dickinson_check(demo):
    demo.execute("SAVEPOINT one_dollar")
    try:
        demo.execute("UPDATE revision SET first_val = first_val + 1 WHERE eid = 10795 AND \"end\" = '2024-09-30'")
        with pytest.raises(ValueError, match="does not tie"):
            build_cases(demo, cache=FIXTURES, signed={})
    finally:
        demo.execute("ROLLBACK TO one_dollar")
        demo.execute("RELEASE one_dollar")


def test_every_amount_in_the_data_traps_stands_on_an_sec_page(cases):
    """These four tables come from the SEC's data file. The same amounts have to be in the filing itself."""
    for name in ("scope", "ntap", "adm", "edge"):
        found = {millions(float(e["usd"]), *digits) for e in ledger() if e["used_in"] == f"case {name}" for digits in ((), (1,))}
        shown = {cell for row in cases[name]["table"]["rows"] for cell in row[1:] if re.fullmatch(r"\d[\d,]{3,}(\.\d)?", cell)}
        assert shown and shown <= found, (name, shown - found)


def test_traps(cases):
    tags = {r[0]: r[1:] for r in cases["scope"]["table"]["rows"]}
    assert tags["BlackRock 2024"] == ["12,794", "20,407", "20,407"] and tags["MetLife 2025"] == ["77,084", "2,436", "77,084"]
    assert "$12,640 million" in cases["scope"]["open"] and "$9,931 million" in cases["scope"]["open"]
    assert [r[1] for r in cases["ntap"]["table"]["rows"]] == ["Apr 25, 2020", "May 1, 2020", "May 1, 2020"]
    assert all(r[1] == r[2] and r[3] == "0" for r in cases["adm"]["table"]["rows"]) and len(cases["adm"]["table"]["rows"]) == 3
    assert cases["edge"]["raw"]["admitted"] == 0 and "10-KT that covers 153 days" in cases["edge"]["summary"]


def test_bank_of_america_is_traced_not_tied(cases):
    moved = {row[0]: row[3] for row in cases["bac"]["bridge"]["rows"]}
    assert moved == {"Net interest income": "0", "Fees and commissions": "0", "Market making and similar activities": "0", "Other income (loss)": "4,188", "Total revenue": "4,188"}
    assert [line["value"] for line in cases["bac"]["tie"]] == ["4,188", "4,398", "−210", "−210", "0"]  # more revenue, less profit
    assert cases["bac"]["state"] == "Traced to one line" and "does not give the $4,188 million" in cases["bac"]["open"]


# Signing

def test_a_signature_needs_a_name_a_real_date_and_a_seal(tmp_path):
    rows = ["item,what_to_check,signed_by,signed_on,seal", "bdx,x,,,", "bax,x,RM,,s", "jnj,x,,2027-01-04,s", "gpn,x,RM,2027-01-04,", "bac,x,RM,2027-01-04,s"]
    path = tmp_path / "signoff.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert signoffs(path) == {"bac": dict(on="2027-01-04", by="RM", seal="s")}
    path.write_text("\n".join([*rows, "ge,x,RM,yesterday,s"]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        signoffs(path)


@pytest.mark.parametrize("n", [0, 1, 5, 10])
def test_any_number_of_signatures_builds_and_reads_right(demo, cases, tmp_path, n):
    from engine.build_site import render_site
    payload = build_payload(demo, cache=FIXTURES, signed=signature(cases, *IDS[:n]))
    assert (payload["signoff"]["done"], payload["signoff"]["complete"], payload["signoff"]["outdated"]) == (str(n), n == 10, [])
    render_site(payload, tmp_path)
    page = (tmp_path / "cases" / "bdx.html").read_text(encoding="utf-8")
    assert ("Reviewed and signed by RM on Jan 4, 2027" in page) == (n > 0) and ("Not reviewed by the author yet" in page) == (n == 0)
    assert payload["cases"][4]["status"] == "open"  # a signature never closes a case that does not tie


def test_the_authors_notes_show_only_on_a_signed_case(demo, cases):
    notes = {"bdx": [dict(question="Why?", answer="Because the two years describe two companies."), dict(question="And?", answer="")]}
    build = lambda signed: next(c for c in build_cases(demo, cache=FIXTURES, signed=signed, notes=notes) if c["id"] == "bdx")["notes"]
    assert build({}) == [] and [n["question"] for n in build(signature(cases, "bdx"))] == ["Why?"]
    assert len(reviewer_notes()["bdx"]) == 3


def test_signing_asks_for_the_figures_before_it_shows_them(demo, tmp_path, monkeypatch, capsys):
    for name in ("signoff.csv", "reviewer_notes.csv", "source_check.csv", "core_cases.json", "case_evidence.json"):
        (tmp_path / name).write_bytes((DATA_DIR / name).read_bytes())
    monkeypatch.setattr(sign, "DATA_DIR", tmp_path)
    monkeypatch.setattr(sign, "build_cases", lambda conn: build_cases(conn, cache=FIXTURES, signed={}, notes={}))
    case = next(c for c in build_cases(demo, cache=FIXTURES, signed={}) if c["id"] == "bdx")
    right = [e["printed_as"] for e in sign.to_read(demo, case)]
    assert "$3,358" in right and "$16,820" in right and "$19,372" in right
    typed = iter([right[0].replace("$", ""), "9,999"])
    assert not sign.review(demo, "bdx", lambda prompt: next(typed)) and "Nothing was signed" in capsys.readouterr().out
    assert (tmp_path / "signoff.csv").read_bytes() == (DATA_DIR / "signoff.csv").read_bytes()
    typed = iter([*right, "one", "two", "three", "Test"])
    assert sign.review(demo, "bdx", lambda prompt: next(typed))
    assert (signoffs(tmp_path / "signoff.csv")["bdx"]["by"], signoffs(tmp_path / "signoff.csv")["bdx"]["seal"]) == ("Test", case["seal"])
    assert [n["answer"] for n in reviewer_notes(tmp_path / "reviewer_notes.csv")["bdx"]] == ["one", "two", "three"]


# One decision, everywhere

def test_the_questions_get_their_answers_from_the_decision_table(full):
    payload = build_payload(full, signed={})
    assert [(q["ticker"], q["answer"], q["rate"], q["filing"]) for q in payload["desk"]] == [
        ("MU", "publish", "−49.5%", "−49.5%"), ("DELL", "hold", "−6.4%", "+1.7%"), ("NVDA", "publish", "+125.9%", "+125.9%"),
        ("DHR", "hold", "+11.3%", "+32.2%"), ("ADM", "publish", "−7.5%", "−7.5%"), ("BAC", "hold", "+8.2%", "+3.8%")]
    # Same shape for all six, so the picture does not give the answer away before the call.
    assert {(len(q["reports"]["rows"]), len(q["reports"]["columns"])) for q in payload["desk"]} == {(2, 4)}


def test_the_page_the_command_line_and_the_download_agree_on_every_stopped_rate(full, monkeypatch, capsys):
    """The review found 48 of 98 stopped rates that the page would have published, and 20 companies the command line cleared."""
    stopped = full.execute("""SELECT q.eid, i.ticker, q."end", q.verdict FROM review_queue q JOIN issuers i USING (eid)""").fetchall()
    assert len(stopped) == 98
    names, queue = display_names(), {(r["ticker"], r["fiscal_year_end"]): r["decision"] for r in build_payload(full, signed={})["queue"]}
    called = {}
    for eid, ticker, end, call in stopped:
        assert verdict(full, eid, end) == call == queue[ticker, end]
        assert judge(full, eid, end, names)["answer"] == ("hold" if call == "HOLD" else "publish")
        called.setdefault(ticker, set()).add(call)
    for ticker, calls in called.items():
        cli.show(full, ticker)
        said = capsys.readouterr().out
        assert said.count("\nHOLD  ") == sum(t == ticker and c == "HOLD" for _, t, _, c in stopped), ticker
        assert not ("HOLD" in calls and "PUBLISH" in said), ticker
    bny = judge(full, 1390777, "2022-12-31", names)
    assert bny["answer"] == "hold" and (bny["rate"], bny["filing"]) == ("+3.8%", "+2.8%")


def test_the_author_answers_first_and_can_stop_and_go_on(tmp_path, monkeypatch, capsys):
    """Answers are saved one by one, the key shows only at the end, and changing an answer later undoes the signature."""
    for name in ("items.jsonl", "gold.csv"):
        (tmp_path / name).write_bytes((EVAL_DIR / name).read_bytes())
    (tmp_path / "signoff.csv").write_bytes((DATA_DIR / "signoff.csv").read_bytes())
    monkeypatch.setattr(sign, "DATA_DIR", tmp_path)
    typed = iter(["1", "5", ""])
    assert not sign.review_questions("labels", lambda prompt: next(typed), tmp_path) and human.agreement("labels", tmp_path) is None
    said = capsys.readouterr().out
    assert "2 of 24 answered and saved" in said and "the key says" not in said
    typed = iter([*["1"] * 22, "RM"])
    assert sign.review_questions("labels", lambda prompt: next(typed), tmp_path)
    result = human.agreement("labels", tmp_path)
    with (EVAL_DIR / "gold.csv").open(encoding="utf-8") as fh:
        key = [r["verdict"] for r in csv.DictReader(fh)]
    assert result["total"] == "24" and int(result["agreed"]) == sum(k == "SUPPORTED" for i, k in enumerate(key) if i != 1) + (key[1] == "NOT_STATED")
    saved = signoffs(tmp_path / "signoff.csv")["labels"]["seal"]
    assert saved == human.seal("labels", tmp_path)
    answers = tmp_path / "human_labels.csv"
    answers.write_text(answers.read_text().replace("SUPPORTED", "PARTIAL", 1), encoding="utf-8")
    assert saved != human.seal("labels", tmp_path)


def test_an_unsigned_or_outdated_check_of_the_labels_does_not_show(demo):
    for signed in ({}, {"blind": dict(on="2027-01-06", by="RM", seal="made up")}):
        assert build_payload(demo, cache=FIXTURES, signed=signed)["signoff"]["blind"] is False


def test_question_list_names_six_rates():
    with (DATA_DIR / "desk.csv").open(encoding="utf-8") as fh:
        assert len(list(csv.DictReader(fh))) == 6
