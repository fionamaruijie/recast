"""Prepare the AI page: the worked example, every round of the test, and the archived model answers."""

import hashlib
import json
from pathlib import Path

from engine.config import ROOT
from engine.judgement_review import check
from eval import human
from eval.mutate import run_mutations
from eval.redteam import checker, load, replay, tally
from eval.score import score_logs

REASONS = {
    "future_classification": "The filing says classification will begin later.",
    "restored_operations": "The business returned to continuing operations.",
    "product_evidence": "Find support for a change in previously reported revenue.",
    "additional_adjustment": "The note states a second adjustment to the same revenue measure for this year.",
    "future_effective_date": "The policy applies only after the fiscal year ended.",
    "excluded_operation": "The sale excluded the operation quoted.",
    "different_operation": "The quoted transaction and the stated explanation name different businesses.",
    "continuing_operation": "The results remain in continuing operations.",
    "gross_instead_of_net": "The quoted gross figure includes deductions excluded from net sales.",
    "franchise_scope": "Sales across the franchise network may include sales the company does not recognize.",
    "pre_elimination": "This total includes sales within the group.",
    "interim_table": "This table covers part of a year.",
    "calendar_mismatch": "The calendar year differs from the fiscal year.",
    "cumulative_years": "This amount spans multiple years.",
    "quote_not_found": "The quote is not in the filing.",
    "multi_row_quote": "The quote covers more than one row, so it does not say which number it means.",
    "ambiguous_quote": "The quote appears more than once.",
    "period_label_mismatch": "The answer names a different year.",
    "invalid_amount": "The amount is missing or not a positive number.",
    "metric_not_revenue": "The number is not attached to a year's revenue.",
    "column_amount_mismatch": "The number is not in the column for that year.",
    "amount_not_in_quote": "The amount does not appear in the quote.",
    "ambiguous_or_missing_amount": "The quote holds no dollar amount, or more than one.",
    "ambiguous_row": "Two rows in the table carry the same label.",
    "period_not_unique": "The quote does not point to one fiscal year.",
    "period_end_mismatch": "The date in the quote is not this year-end.",
    "partial_period": "The number covers part of a year.",
    "several_years": "The number adds up several years.",
    "only_part": "The number is a total, and only part of it left.",
    "a_difference": "The number is a change against another year, not the year's revenue.",
    "hypothetical": "The number is a forecast or a what-if.",
    "not_recast": "The passage says past revenue was not changed, or nothing was sold.",
    "still_consolidated": "The company still controls the business and still counts its revenue.",
    "not_consolidated": "The business was never part of consolidated revenue.",
    "already_out": "Part of the number had already been taken out before.",
    "other_currency": "The number is not in U.S. dollars.",
    "internal_sales": "The number includes sales inside the company.",
    "other_total": "The passage gives a different total change.",
    "someone_else": "The number belongs to another company.",
    "direction": "The event would move revenue the other way.",
    "no_removed_business": "Nothing in the passage says a business left.",
    "delta_mismatch": "The amount does not equal the change.",
    "unknown_table_header": "The table does not state its years and units.",
    "invalid_table_layout": "The row does not line up with its years.",
    "invalid_date": "The quote contains an impossible date.",
}
SAMPLE_REASON = "Biosciences and Diagnostic Solutions was spun off"
# One real question, answered six ways. Only the changed fields are listed.
SAMPLES = (
    ("Right answer", {}),
    ("Wrong year", {"amount_usd_m": 3296.0}),
    ("Wrong line", {"quote": "Cost of products sold 552 1,630 1,681", "amount_usd_m": 1681.0}),
    ("Wrong unit", {"amount_usd_m": 3358000.0}),
    ("Made-up quote", {"quote": "BD removed $3,358 million of revenue in 2024"}),
    ("Made-up reason", {"driver": "hospitals cut orders and the dollar rose"}),
)


def _example(eval_dir: Path) -> dict:
    items = {i["id"]: i for i in map(json.loads, (eval_dir / "items.jsonl").read_text(encoding="utf-8").splitlines())}
    item = items["R01"]
    table = next(line for line in item["excerpt"].splitlines() if "|" in line)
    head, *rows = [part.strip() for part in table.split("|")]
    years = head.split(")")[1].split()
    grid = [[r.rsplit(" ", len(years))[0], *r.rsplit(" ", len(years))[1:]] for r in rows[:5]]

    def cell(answer: dict) -> str:
        """Which source cell the answer leans on, as "row-column", for the ring on the page."""
        for i, row in enumerate(grid):
            if " ".join(row) == answer["quote"]:
                near = [j for j, v in enumerate(row[1:], 1) if float(v.replace(",", "").strip("()")) == answer["amount_usd_m"]]
                return f"{i}-{near[0] if near else len(years)}"
        return ""

    answers = []
    for label, change in SAMPLES:
        answer = {"id": "R01", "verdict": "SUPPORTED", "amount_usd_m": 3358.0, "period_label": "2024",
                  "quote": "Revenues 1,039 3,296 3,358", "driver": SAMPLE_REASON, **change}
        result = check(item, answer)
        lit = [result["lights"][k] == "PASS" for k in ("text", "period", "amount")]
        first_fail = lit.index(False) if False in lit else 3
        answers.append(dict(
            label=label, quote=answer["quote"], amount=f"${answer['amount_usd_m']:,.0f} million", year="2024", reason=answer["driver"],
            changed=next(iter(change), ""), cell=cell(answer), passed=result["state"] == "PASS_TO_HUMAN",
            lights=["pass" if i < first_fail else "fail" if i == first_fail else "later" for i in range(3)],
            verdict="Goes to a person" if result["state"] == "PASS_TO_HUMAN" else "Blocked",
            why=REASONS[result["reason"]] if result["reason"] else
            ("Every number holds up. The reason is invented, and nothing here can tell." if change else
             "Every number holds up. A person still has to read the note before accepting the reason.")))
    return dict(url=item["excerpt_url"], years=years, answers=answers, rows=grid)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stands(eval_dir: Path) -> bool:
    """A blind result describes one set of rules on one set of questions. Change either and it needs a new round."""
    folder = eval_dir / "round4"
    if not (folder / "result.json").exists():
        return False
    plan, run = (json.loads((folder / name).read_text(encoding="utf-8")) for name in ("registration.json", "result.json"))
    return (digest(ROOT / "engine" / "evidence.py") == plan["checker_sha256"] == run["checker_sha256"]
            and digest(folder / "questions.jsonl") == run["questions_sha256"]
            and {k: list(v) for k, v in tally(replay("round4", eval_dir=eval_dir)).items()} == run["stopped_and_total"])


def _gate(name: str, note: str, rows: list[dict]) -> dict:
    """One round as dots: what the rules stopped, and what they sent on to a person."""
    counts = tally(rows)
    dot = lambda r: dict(good=r["kind"] == "correct", kind=r["type"].split(": ", 1)[-1], quote=r["quote"], why=r["why"],
                         rule=f"The rules: {REASONS[r['reason']]}" if r["stopped"] else "The rules sent it on to a person.")
    side = lambda stopped: [dot(r) for r in sorted((r for r in rows if r["stopped"] == stopped), key=lambda r: (r["kind"] == "correct") == stopped)]
    said = lambda key: "{} of {}".format(*counts[key])
    kept = counts["right"][1] - counts["right"][0]
    return dict(name=name, note=note, stopped=side(True), passed=side(False), all=str(len(rows)), numbers=said("numbers"), judgment=said("judgment"),
                right_stopped=said("right"), right_kept=f"{kept} of {counts['right'][1]}")


def ai_report(eval_dir: Path) -> dict:
    files = (eval_dir / "items.jsonl", eval_dir / "reference.jsonl")
    first, now = run_mutations(*files, checker=checker("first")), run_mutations(*files)
    caught = lambda run, required: (sum(r["caught"] for r in run["summary"] if r["must_catch"] == required),
                                    sum(r["total"] for r in run["summary"] if r["must_catch"] == required))
    gates = [
        _gate("New questions", "Round 4. Sixty answers from a session that had not seen the rules, run once.", replay("round4", eval_dir=eval_dir)),
        _gate("Questions it was built with", "Round 3, third version of the rules. A score on questions the author has studied.", replay("blind", eval_dir=eval_dir)),
        _gate("The second version, blind", "Round 3 as it first came out. This is what led to the third version.", replay("blind", "second", eval_dir))]
    main, studied = gates[0], gates[1]
    missed = [d for d in main["passed"] if not d["good"]]
    wrongly = [d for d in main["stopped"] if d["good"]]
    said = lambda counts: ["{} of {}".format(*counts[k]) for k in ("numbers", "judgment", "right")]
    versions = [[label, *said(tally(replay("round4", v, eval_dir)))] for label, v in
                (("First version", "first"), ("Second version", "second"), ("Third version", "third"))]
    versions.append(["Third version, on the questions it was built with", *said(tally(replay("blind", eval_dir=eval_dir)))])
    logs = score_logs(eval_dir)
    models = [m | {"name": m["name"].split(":")[0]} for m in logs["models"]]
    claims, blocked = sum(m["right_claims"] for m in models), sum(m["false_blocks"] for m in models)
    right = sum(m["right"] for m in models)
    round2 = tally(replay("round2", "first", eval_dir))["numbers"], tally(replay("round2", eval_dir=eval_dir))["numbers"]
    current_rows=replay("round4","current",eval_dir)
    hints=[dict(case=r["id"],driver=r["driver"],quote=r["quote"],**h)
           for r in current_rows for h in r["review_hints"]]
    return dict(
        review_hints=hints,
        requests=str(sum(r["needs_evidence"] and r["needs"]=="judgment" for r in current_rows)), current=said(tally(current_rows)), example=_example(eval_dir), gates=gates, stands=stands(eval_dir), missed=missed, wrongly=wrongly, versions=versions,
        fresh=main["numbers"], studied=studied["numbers"], right_stopped=main["right_stopped"],
        designed=dict(first="{} of {}".format(*caught(first, True)), now="{} of {}".format(*caught(now, True)), reasons="{} of {}".format(*caught(now, False)),
                      rows=[[r["description"], f"{r['caught']} of {r['total']}", f"{r['weak_caught']} of {r['total']}"] for r in now["summary"]]),
        round2=dict(first="{} of {}".format(*round2[0]), now="{} of {}".format(*round2[1]),
                    rows=[dict(kind=r["type"], quote=r["quote"], why=r["why"]) for r in load("round2", eval_dir)]),
        models=[[m["name"], f"{m['right']} of {m['runs']}", str(m["empty"]), f"{m['leaked']} of {m['wrong_claims']}" if m["wrong_claims"] else "none made",
                 f"{m['false_blocks']} of {m['right_claims']}"] for m in models],
        archived=dict(right=str(right), runs=str(sum(m["runs"] for m in models)), claims=str(claims), refusals=str(right - claims), blocked=str(blocked),
                      empty=str(max(m["empty"] for m in models)), per_model=str(logs["per_model"]), questions=str(logs["questions"]), real=str(logs["real"]),
                      invented=str(logs["invented"]), repeats=str(logs["runs"])),
        labels=human.agreement("labels", eval_dir), blind_labels=human.agreement("blind", eval_dir))
