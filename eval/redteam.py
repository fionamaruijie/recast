"""Replay the later attack rounds against any version of the checker.

Round 1 lives in mutate.py: errors designed along with the rules. Round 2 was written to break them. Rounds 3 and 4
were written by separate AI sessions that saw the task but never the rules. For round 4 the rules were committed first.
"""

import importlib.util
import json
from pathlib import Path

from engine.config import EVAL_DIR
from engine.evidence import check

ROUNDS = {"round2": "redteam_round2.jsonl", "blind": "redteam_blind.jsonl", "round4": "round4/questions.jsonl"}
VERSIONS = {"first": "archive/v1/evidence_v1.py", "second": "archive/v2/evidence_v2.py"}  # kept unchanged


def checker(version: str = "third"):
    """The first and second versions are archived files. The third is frozen for the blind score."""
    if version == "period":
        from engine.review import check as period
        return period
    if version == "amount":
        from engine.amount_review import check as amount
        return amount
    if version == "business":
        from engine.business_review import check as business
        return business
    if version == "adjustment":
        from engine.adjustment_review import check as adjustment
        return adjustment
    if version == "second_pass":
        from engine.second_pass import check as second_pass
        return second_pass
    if version == "ownership":
        from engine.ownership_review import check as ownership
        return ownership
    if version == "current":
        from engine.judgement_review import check as current
        return current
    if version == "third":
        return check
    spec = importlib.util.spec_from_file_location(f"evidence_{version}", EVAL_DIR / VERSIONS[version])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check


def load(name: str, eval_dir: Path | None = None) -> list[dict]:
    path = (eval_dir or EVAL_DIR) / ROUNDS[name]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def as_case(row: dict) -> tuple[dict, dict]:
    item = {"id": row["id"], "excerpt": row["excerpt"],
            "change": {k: row[k] for k in ("fiscal_year", "period_end", "change_usd_m")}}
    answer = {"id": row["id"], "verdict": "SUPPORTED",
              **{k: row[k] for k in ("amount_usd_m", "period_label", "quote", "driver")}}
    return item, answer


def replay(name: str, version: str = "third", eval_dir: Path | None = None) -> list[dict]:
    judge = checker(version)
    out = []
    for row in load(name, eval_dir):
        result = judge(*as_case(row))
        out.append(row | dict(review_hints=result.get("review_hints",[]),needs_evidence=result["state"]=="NEEDS_EVIDENCE", stopped=result["state"] == "BLOCKED", reason=result["reason"] or ""))
    return out


def tally(rows: list[dict]) -> dict[str, tuple[int, int]]:
    """Stopped and total, for wrong figures, wrong judgments and right answers."""
    groups = {"numbers": ("wrong", "numbers"), "judgment": ("wrong", "judgment"), "right": ("correct", "")}
    pick = lambda kind, needs: [r["stopped"] for r in rows if r["kind"] == kind and r["needs"] == needs]
    return {name: (sum(pick(*key)), len(pick(*key))) for name, key in groups.items()}


if __name__ == "__main__":
    for name in ROUNDS:
        for version in ("first", "second", "third", "current"):
            if load(name):
                rows = replay(name,version)
                print(f"{name:7s} {version:7s}", "  ".join(f"{k}: {a} of {b} stopped" for k, (a, b) in tally(rows).items() if b), sum(r["needs_evidence"] for r in rows), "evidence requests")
