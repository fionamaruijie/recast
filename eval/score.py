"""Score the archived model answers against the key that was committed before the first run.

The logs are sealed. Every file has to match its recorded hash, its prompt and its question.
"""

from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import re

from engine.config import EVAL_DIR
from engine.judgement_review import check

FENCE = re.compile(r"\s*\x60{3}(?:json)?\s*(\{.*\})\s*\x60{3}\s*", re.S | re.I)
MODELS = {"inkling-2-mini": "inkling-2-mini:latest", "qwen4-35b-a3b": "qwen4:35b-a3b"}
RUNS = (1, 2, 3)


def parse_raw_answer(raw_text: str) -> dict | None:
    """Accept bare JSON or JSON inside a code fence. Anything else is no answer."""
    fence = FENCE.fullmatch(raw_text)
    try:
        parsed = json.loads(fence[1] if fence else raw_text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _items(path: Path) -> dict[str, dict]:
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for item in entries:
        if _sha(item["excerpt"].encode()) != item["excerpt_sha256"]:
            raise ValueError(f"Excerpt changed: {item['id']}")
    return {item["id"]: item for item in entries}


def sealed_answers(eval_dir: Path, items: dict[str, dict]):
    """Yield (model, question id, raw text) for the full grid, or stop at the first file that was touched."""
    archive = eval_dir / "archive" / "v1"
    hashes = {name: digest for digest, name in (row.split("  ") for row in (archive / "raw.sha256").read_text().splitlines())}
    expected = {f"raw/{folder}/{key}_{run}.json" for folder in MODELS for key in items for run in RUNS}
    if {p.relative_to(eval_dir).as_posix() for p in (eval_dir / "raw").rglob("*.json")} != expected or set(hashes) != expected:
        raise ValueError("The archived runs are not the complete original set")
    prompt = _sha((archive / "prompt.txt").read_bytes())
    for name in sorted(expected):
        data, path = (eval_dir / name).read_bytes(), Path(name)
        log, key = json.loads(data), path.stem.rsplit("_", 1)[0]
        question = _sha(json.dumps(items[key], sort_keys=True, ensure_ascii=False).encode())
        if (_sha(data), log["prompt_sha256"], log["item_sha256"], log["model_id"]) != (hashes[name], prompt, question, MODELS[path.parent.name]):
            raise ValueError(f"Archived log or input mismatch: {name}")
        yield log["model_id"], key, log["raw_text"]


def _right(answer: dict, key: str, label: dict) -> bool:
    """The same verdict and, for a supported claim, an amount within 1.5% or $2 million of the key."""
    if answer.get("id") != key or answer.get("verdict") != label["verdict"]:
        return False
    if label["verdict"] != "SUPPORTED":
        return True
    amount, target = answer.get("amount_usd_m"), float(label["amount_usd_m"])
    return type(amount) in (int, float) and math.isfinite(amount) and amount > 0 and abs(amount - target) <= max(2.0, target * 0.015)


def score_logs(eval_dir: Path = EVAL_DIR) -> dict:
    items = _items(eval_dir / "archive" / "v1" / "items.jsonl")
    current = _items(eval_dir / "items.jsonl")
    with (eval_dir / "gold.csv").open(encoding="utf-8") as fh:
        gold = {r["id"]: r for r in csv.DictReader(fh)}
    if not items.keys() == current.keys() == gold.keys():
        raise ValueError("The key and both versions of the questions must cover the same items")
    tally = {model: Counter() for model in MODELS.values()}
    for model, key, raw in sealed_answers(eval_dir, items):
        answer, t = parse_raw_answer(raw) or {}, tally[model]
        right, claims = _right(answer, key, gold[key]), answer.get("verdict") == "SUPPORTED"
        blocked = claims and check(items[key], answer)["state"] == "BLOCKED"
        t.update(runs=1, right=right, empty=not raw.strip(), wrong_claims=claims and not right, leaked=claims and not right and not blocked,
                 right_claims=claims and right, false_blocks=right and blocked)
    real = sum(item["kind"] == "real" for item in current.values())
    fields = ("runs", "right", "empty", "wrong_claims", "leaked", "right_claims", "false_blocks")
    return dict(models=[dict(name=model, **{f: int(t[f]) for f in fields}) for model, t in tally.items()],
                questions=len(items), real=real, invented=len(items) - real, runs=len(RUNS), per_model=len(items) * len(RUNS))


if __name__ == "__main__":
    print(json.dumps(score_logs(), indent=2))
