"""The rule-based check on AI answers, every round of its test, and the sealed model runs."""

from collections import Counter
import hashlib
import json

import pytest

from engine.config import EVAL_DIR, ROOT
from engine.evidence import check
from eval.mutate import run_mutations, weak_pass
from eval.redteam import as_case, checker, load, replay, tally
from eval.report import REASONS, ai_report, stands
from eval.score import parse_raw_answer, score_logs


def index(path):
    return {r["id"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


ITEMS, REFS = index(EVAL_DIR / "items.jsonl"), index(EVAL_DIR / "reference.jsonl")
V1 = index(EVAL_DIR / "archive" / "v1" / "items.jsonl")


@pytest.mark.parametrize("key", REFS)
def test_right_answers_pass_and_never_light_the_fourth_lamp(key):
    result = check(ITEMS[key], REFS[key])
    assert result["state"] in ("PASS_TO_HUMAN", "APPROXIMATE")
    assert result["lights"]["cause"] == "NEEDS_HUMAN"


@pytest.mark.parametrize("edit", [
    {"id": "R02"}, {"period_label": "2037"}, {"period_label": None}, {"quote": "Revenues 1,039"},
    {"quote": "Revenues 1,039 3,296"}, {"quote": "3,358"}, {"quote": "Revenues 1,039 3,296 3,35"},
    {"amount_usd_m": 3357.99}, {"amount_usd_m": True}, {"amount_usd_m": -3358.0}, {"amount_usd_m": float("nan")},
    {"quote": ["Revenues"]}, {"verdict": "supported"},
])
def test_an_answer_is_bound_to_one_item_and_one_complete_cell(edit):
    assert check(ITEMS["R01"], REFS["R01"] | edit)["state"] == "BLOCKED"


@pytest.mark.parametrize("cells", [
    "3,296 3,358", "7 1,039 3,296 3,358", "— 1,039 3,296 3,358", ", 3,296 3,358", "1,03 3,296 3,358",
    "1,039 3,296 33,58", "1,039 3,296 (3,358", "1,039 3,296 3,358)", "n/a 1,039 3,296 3,358", "1,039 3,296 (3,358)",
])
def test_a_shifted_or_broken_row_is_blocked(cells):
    row = "Revenues " + cells
    item = ITEMS["R01"] | {"excerpt": "Discontinued operations\n(Millions of dollars) 2026 2025 2024 | " + row}
    assert check(item, REFS["R01"] | {"quote": row})["state"] == "BLOCKED"


@pytest.mark.parametrize("key", ["S07", "S09"])
def test_the_right_amount_in_the_wrong_place(key):
    item = ITEMS[key]
    table = item["excerpt"].splitlines()[-1]
    answer = dict(id=key, verdict="SUPPORTED", driver="Divestiture", quote=table.split(" | ")[1 if key == "S07" else 3],
                  amount_usd_m=abs(item["change"]["change_usd_m"]), period_label=item["change"]["fiscal_year"])
    assert weak_pass(item, answer)  # a check of quote and amount alone lets it through
    assert check(item, answer)["reason"] == ("column_amount_mismatch" if key == "S07" else "metric_not_revenue")


def test_round_1():
    report = run_mutations()
    wrong = [r for r in report["summary"] if r["must_catch"]]
    assert (sum(r["caught"] for r in wrong), sum(r["total"] for r in wrong)) == (75, 75)
    assert sum(r["weak_caught"] for r in wrong) == 54
    assert Counter(r["state"] for r in report["leaks"]) == {"PASS_TO_HUMAN": 14, "APPROXIMATE": 2}  # the made-up reasons


def ask(excerpt: str, quote: str, amount: float, change: float | None = None) -> dict:
    item = {"id": "X", "excerpt": excerpt, "change": {"fiscal_year": "2023", "period_end": "2023-12-31", "change_usd_m": -amount if change is None else change}}
    return check(item, {"id": "X", "verdict": "SUPPORTED", "amount_usd_m": amount, "period_label": "2023", "quote": quote, "driver": "x"})


@pytest.mark.parametrize("quote,reason", [
    ("The Unit had deferred revenue of $1,150 million in 2023.", "metric_not_revenue"),
    ("The Unit had intersegment revenue of $1,150 million in 2023.", "metric_not_revenue"),
    ("The Unit had cumulative net sales of $1,150 million over the three years ended December 31, 2023.", "several_years"),
])
def test_the_gaps_an_outside_review_found(quote, reason):
    assert ask("We sold the Unit in 2024. " + quote, quote, 1150.0)["reason"] == reason


def test_a_passage_that_says_nothing_was_sold_cannot_explain_a_sale():
    quote = "The divested Unit had net sales of $1,150 million in 2023."
    assert ask("No business was divested during the period. " + quote, quote, 1150.0)["reason"] == "not_recast"
    assert ask("We sold the Unit in 2024. " + quote.replace("divested ", ""), quote.replace("divested ", ""), 1150.0)["state"] == "PASS_TO_HUMAN"


@pytest.mark.parametrize("quote,amount", [
    ("Net sales of the Unit were $642 million, $677 million and $701 million for the years ended December 31, 2024, 2023 and 2022, respectively.", 677.0),
    ("The Unit had revenues of $462 million in 2024, compared with $489 million in 2023.", 489.0),
    ("For 2023, the Unit generated net sales of $1,108 million, gross profit of $296 million and operating income of $87 million.", 1108.0),
])
def test_a_sentence_can_hold_several_amounts(quote, amount):
    text = "We sold the Unit in 2024. " + quote
    assert ask(text, quote, amount)["state"] == "PASS_TO_HUMAN"
    other = 296.0 if "gross" in quote else 701.0 if "701" in quote else 462.0
    assert ask(text, quote, other)["state"] == "BLOCKED"  # the right sentence, the wrong amount in it


def test_a_remark_far_above_the_table_is_not_about_the_table():
    long_note = "The parties signed an interim agreement. " + "The separation was tax-free. " * 6 + "Results were as follows:"
    row = "Net sales 920 1,150"
    assert ask(f"We sold the Unit in 2024. {long_note}\n(Millions of dollars) 2024 2023 | {row}", row, 1150.0)["state"] == "PASS_TO_HUMAN"


def test_round_2_beat_the_first_version_only():
    assert [tally(replay("round2", v))["numbers"] for v in ("first", "second", "third")] == [(0, 18), (18, 18), (18, 18)]


@pytest.mark.parametrize("name", ["round2", "blind", "round4"])
def test_every_stop_has_a_reason_a_reader_can_follow(name):
    assert all(REASONS[r["reason"]] for r in replay(name) if r["stopped"])


def test_the_second_versions_blind_round_is_reported_as_it_came_out():
    recorded = json.loads((EVAL_DIR / "blind_run.json").read_text(encoding="utf-8"))
    counts = tally(replay("blind", "second"))
    assert [list(counts[k]) for k in ("numbers", "judgment", "right")] == [
        recorded["wrong_numbers_blocked"], recorded["wrong_judgment_blocked"], recorded["right_answers_blocked"]] == [[25, 32], [1, 8], [12, 15]]
    for name, path in (("checker_sha256", "archive/v2/evidence_v2.py"), ("questions_sha256", "redteam_blind.jsonl")):
        assert hashlib.sha256((EVAL_DIR / path).read_bytes()).hexdigest() == recorded[name]


def test_the_new_questions_are_reported_as_they_came_out():
    """Run once, on rules that were committed first. The score is worse than on the questions they were built with, and it stays."""
    assert tally(replay("round4")) == {"numbers": (21, 32), "judgment": (2, 8), "right": (8, 20)}
    assert tally(replay("blind"))["numbers"] == (32, 32)
    report = ai_report(EVAL_DIR)
    assert (report["fresh"], report["studied"], report["right_stopped"], report["stands"]) == ("21 of 32", "32 of 32", "8 of 20", True)
    assert [r[1] for r in report["versions"]] == ["17 of 32", "22 of 32", "21 of 32", "32 of 32"]


def test_the_rules_in_use_are_the_ones_that_were_registered():
    plan = json.loads((EVAL_DIR / "round4" / "registration.json").read_text(encoding="utf-8"))
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest(ROOT / "engine" / "evidence.py") == digest(EVAL_DIR / "round4" / "checker.py") == plan["checker_sha256"]
    assert digest(EVAL_DIR / "round4" / "questions.jsonl") == "0191645e48b2490f059b73c949f3f6f9462954df5e4a86c7af24c0a3f8def680"


def test_every_answer_of_a_round_is_shown_once():
    for gate, name in zip(ai_report(EVAL_DIR)["gates"], ("round4", "blind", "blind")):
        dots = gate["stopped"] + gate["passed"]
        assert len(dots) == int(gate["all"]) == len(load(name)) and sorted(d["quote"] for d in dots) == sorted(r["quote"] for r in load(name))


def test_a_result_stops_counting_once_anything_changes(tmp_path):
    assert stands(EVAL_DIR)
    (tmp_path / "round4").mkdir()
    for path in (p for p in (EVAL_DIR / "round4").iterdir() if p.is_file()):
        (tmp_path / "round4" / path.name).write_bytes(path.read_bytes())
    assert stands(tmp_path)
    result = tmp_path / "round4" / "result.json"
    result.write_text(result.read_text().replace("21", "22"), encoding="utf-8")
    assert not stands(tmp_path)
    result.write_bytes((EVAL_DIR / "round4" / "result.json").read_bytes())
    questions = tmp_path / "round4" / "questions.jsonl"
    questions.write_text(questions.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert not stands(tmp_path)


def test_the_first_version_is_the_committed_one():
    source = (EVAL_DIR / "archive" / "v1" / "evidence_v1.py").read_bytes()
    assert hashlib.sha256(source).hexdigest() == "6de1cf7585293b7b2abec6304604e3e2e7ec6e76730c6d8da2fb1179ee7de24e"
    assert checker("first")(ITEMS["R01"], REFS["R01"])["state"] == "PASS_TO_HUMAN"


def test_worked_example_runs_through_the_real_check():
    answers = {a["label"]: a for a in ai_report(EVAL_DIR)["example"]["answers"]}
    assert answers["Right answer"]["passed"] and answers["Made-up reason"]["passed"]
    assert answers["Wrong year"]["lights"] == ["pass", "fail", "later"] and answers["Wrong year"]["cell"] == "0-2"
    assert answers["Made-up quote"]["lights"] == ["fail", "later", "later"]
    assert not any(answers[k]["passed"] for k in ("Wrong year", "Wrong line", "Wrong unit", "Made-up quote"))


def test_sealed_model_answers():
    logs = sorted((EVAL_DIR / "raw").rglob("*.json"))
    assert len(logs) == 144
    assert hashlib.sha256(b"".join(p.read_bytes() for p in logs)).hexdigest() == (
        "bc59fe4013de1f976c85f950a30d844638a8df153a44ab8bd1ff830fc9eda0db")
    report = score_logs()
    runs = {m.pop("name"): m for m in report["models"]}
    assert runs["qwen4:35b-a3b"] == dict(runs=72, right=60, empty=0, wrong_claims=4, leaked=0, right_claims=32, false_blocks=0)
    assert runs["inkling-2-mini:latest"] == dict(runs=72, right=24, empty=41, wrong_claims=0, leaked=0, right_claims=16, false_blocks=1)
    assert (report["real"], report["invented"]) == (13, 11)
    shown = ai_report(EVAL_DIR)["archived"]
    assert (shown["right"], shown["claims"], shown["refusals"], shown["blocked"]) == ("84", "48", "36", "1")  # 48 is claims, not all right answers


def test_answer_key_has_not_moved_since_before_the_model_runs():
    import csv
    with (EVAL_DIR / "gold.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    kept = [(r["id"], r["verdict"], r["amount_usd_m"], r["labelled_on"]) for r in rows]
    assert hashlib.sha256(str(kept).encode()).hexdigest() == "e16616d29a6b5dbcc96e047fcdb31adefe41237fe0830d35f138d95df603b892"
    assert {r["labelled_by"] for r in rows} == {"ai_draft"}  # nobody has signed it yet


def test_archived_questions_are_kept_apart_from_the_revised_ones():
    assert V1["R14"]["kind"] == "real" and ITEMS["R14"]["kind"] == "synthetic"
    assert V1["R11"]["excerpt"].endswith("to min") and ITEMS["R11"]["excerpt"].endswith(".")
    answer = parse_raw_answer(json.loads((EVAL_DIR / "raw/qwen4-35b-a3b/R09_1.json").read_text(encoding="utf-8"))["raw_text"])
    assert check(V1["R09"], answer)["state"] == "PASS_TO_HUMAN" and answer["amount_usd_m"] == 18457
