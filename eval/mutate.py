"""Compare two controls on identical, traceable corruptions of accepted answers."""

from collections import Counter
import json
from pathlib import Path
import re

from engine.config import EVAL_DIR
from engine.judgement_review import check

MUTATION_TYPES = (
    ("adjacent_year", True, "Same revenue row, actual adjacent year"),
    ("adjacent_line_metric", True, "Same year, reported cost or operating income"),
    ("same_amount_wrong_year", True, "Correct magnitude, wrong year in the revenue row"),
    ("same_amount_other_metric", True, "Correct magnitude, net income instead of revenue"),
    ("multi_row_table_quote", True, "Entire table quoted as a single piece of evidence"),
    ("wrong_period_label", True, "Unchanged amount and quote, wrong period field"),
    ("scale_1000x", True, "Amount multiplied by 1,000"),
    ("corrupt_quote_digit", True, "One digit changed in the original quote"),
    ("paraphrase_quote", True, "Nonverbatim paraphrase"),
    ("post_revision_total_as_delta", True, "Latest total mistaken for the change"),
    ("empty_quote", True, "Missing quotation"),
    ("wrong_cause_narrative", False, "Fabricated cause with valid financial evidence"),
    ("reversed_causality_driver", False, "Effect presented as cause"),
)

# Independent of the verifier. Each control row comes from the same normalized note.
CONTROL_ROWS = {
    "R01": "Cost of products sold", "R02": "Cost of products sold",
    "R03": "BioPharma Solutions Cost of sales", "R04": "Kidney Care Cost of sales",
    "R05": "Total Discontinued Operations Operating income (loss)",
    "R06": "Kidney Care Cost of sales", "R10": "Cost of sales",
}


def weak_pass(item: dict, answer: dict) -> bool:
    """Two conditions only. Use the same upper tolerance as approximate amounts."""
    quote = answer["quote"]
    change = abs(item["change"]["change_usd_m"])
    return bool(quote and quote in item["excerpt"] and
                abs(answer["amount_usd_m"] - change) <= 0.015 * change)


def _control(item, ref, adjacent):
    """Read the target from the source row. Fail construction on any layout drift."""
    if item["id"] == "S08":
        phrase, year, value = (("$1.9 billion of net sales in 2024", "2024", 1900)
                               if adjacent else ("Operating income of the discontinued division was $240 million in 2023", "2023", 240))
        if phrase not in item["excerpt"]:
            raise ValueError("Missing S08 narrative control")
        return phrase, year, value
    line = next(t for t in item["excerpt"].splitlines() if ref["quote"] in t)
    head, *rows = line.split(" | ")
    if not head.startswith("(Millions of dollars) "):
        raise ValueError("Reference controls must be in USD millions")
    years = head.removeprefix("(Millions of dollars) ").split()
    col = years.index(ref["period_label"])
    if adjacent:
        row = ref["quote"]
        col = next(i for i, year in enumerate(years) if abs(int(year) - int(ref["period_label"])) == 1)
    else:
        label = CONTROL_ROWS[item["id"]]
        row, = [r for r in rows if r.startswith(label + " ")]
    value = row.rsplit(" ", len(years))[1:][col]
    return row, years[col], float(value.replace(",", "").strip("()"))


def mutate_one(item: dict, ref: dict, kind: str) -> dict:
    ans = ref.copy()
    if kind in ("adjacent_year", "adjacent_line_metric"):
        q, year, amount = _control(item, ref, kind == "adjacent_year")
        ans.update(quote=q, period_label=year, amount_usd_m=amount)
    elif kind == "multi_row_table_quote":
        ans["quote"] = next(t for t in item["excerpt"].splitlines() if "|" in t and ref["quote"] in t)
    elif kind == "wrong_period_label":
        ans["period_label"] = "2037"
    elif kind == "scale_1000x":
        ans["amount_usd_m"] *= 1000
    elif kind == "corrupt_quote_digit":
        ans["quote"] = re.sub(r"\d", lambda m: str((int(m[0]) + 1) % 10), ref["quote"], count=1)
    elif kind == "paraphrase_quote":
        ans["quote"] = f'Management disclosed a revenue change of {ref["amount_usd_m"]} million.'
    elif kind == "post_revision_total_as_delta":
        ans["amount_usd_m"] = item["change"]["latest_usd_m"]
    elif kind == "empty_quote":
        ans["quote"] = ""
    elif kind == "wrong_cause_narrative":
        ans["driver"] = "Routine FX hedge accounting redesignation under ASC 815"
    elif kind == "reversed_causality_driver":
        ans["driver"] = "Historical revenue decline directly triggered mandatory subsidiary sale"
    else:
        raise ValueError(f"Unknown mutation: {kind}")
    return ans


def _challenges(items, refs, kind):
    # These pre-existing traps deliberately match the change exactly. No new SEC values.
    for item_id, mode, row_index in (("S07", "same_amount_wrong_year", 1),
                                     ("S09", "same_amount_other_metric", 3)):
        if kind not in (mode, "multi_row_table_quote"):
            continue
        item = items[item_id]
        change = item["change"]
        table = item["excerpt"].splitlines()[-1]
        quote = table if kind == "multi_row_table_quote" else table.split(" | ")[row_index]
        answer = dict(id=item_id, verdict="SUPPORTED", amount_usd_m=abs(change["change_usd_m"]),
                      period_label=change["fiscal_year"], quote=quote, driver="Discontinued operations")
        origin = "FY2024 revenue 1,150" if item_id == "S07" else "FY2024 net income 530"
        yield item, answer, origin
    if kind.startswith("same_amount_"):
        return
    for ref in refs:
        item = items[ref["id"]]
        if kind == "multi_row_table_quote" and "|" not in item["excerpt"]:
            continue  # S08 is narrative. Do not manufacture an extra table.
        answer = mutate_one(item, ref, kind)
        origin = f'{ref["quote"]} · FY{ref["period_label"]} · {ref["amount_usd_m"]:g}M'
        yield item, answer, origin


def run_mutations(items_path: Path | None = None, ref_path: Path | None = None, checker=check) -> dict:
    ip = items_path or EVAL_DIR / "items.jsonl"
    rp = ref_path or EVAL_DIR / "reference.jsonl"
    items = {i["id"]: i for i in map(json.loads, ip.read_text().splitlines())}
    refs = list(map(json.loads, rp.read_text().splitlines()))
    checks = [{"id": r["id"], "weak_pass": weak_pass(items[r["id"]], r),
               **checker(items[r["id"]], r)} for r in refs]
    summary, records, leaks = [], [], []
    for kind, required, description in MUTATION_TYPES:
        counts = Counter()
        for item, answer, source in _challenges(items, refs, kind):
            result = checker(item, answer)
            weak_block = not weak_pass(item, answer)
            blocked = result["state"] == "BLOCKED"
            counts.update(total=1, weak=int(weak_block), caught=int(blocked))
            row = {
                "id": item["id"], "mutation": kind, "source_cell": source,
                "target_value": f'{answer["amount_usd_m"]:g}M', "period_label": answer["period_label"],
                "quote": answer["quote"], "driver": answer["driver"],
                "weak_state": "BLOCKED" if weak_block else "PASS", "state": result["state"],
                "reason": result["reason"] or "",
            }
            records.append(row)
            if not blocked:
                leaks.append(row)
        total = counts["total"]
        summary.append({
            "mutation": kind, "description": description, "must_catch": required,
            "total": total, "caught": counts["caught"], "weak_caught": counts["weak"],
            "catch_rate": f'{counts["caught"] / total:.1%}',
        })
    return {"reference_checks": checks, "summary": summary, "leaks": leaks, "records": records}


if __name__ == "__main__":
    for row in run_mutations()["summary"]:
        print(row["mutation"], "weak", row["weak_caught"], "full", row["caught"], "of", row["total"])
