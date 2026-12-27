"""Answer the evaluation questions yourself, before the key is shown.

make sign CASE=labels   the 24 questions the models got
make sign CASE=blind    the 60 answers of round 4: right or wrong?

Every answer is saved as it is given, so the work can stop and go on another day. The key stays as it was committed.
Where the two differ, both are kept, and the page reports how often they agree.
"""

import csv
import hashlib
import json
from pathlib import Path

from engine.config import EVAL_DIR
from eval.redteam import load

VERDICTS = {"1": "SUPPORTED", "2": "PARTIAL", "3": "CONTRADICTED", "4": "PERIOD_MISMATCH", "5": "NOT_STATED"}
MEANING = ("1 the excerpt explains the full change   2 only part of it, or another metric   3 it would move revenue the other way\n"
           "4 right event, another year's amount      5 it does not say")
FILES = {"labels": ("human_labels.csv", "gold.csv"), "blind": ("human_blind.csv", "round4/questions.jsonl")}
FIELDS = ("id", "author", "key")


def questions(name: str, eval_dir: Path) -> list[dict]:
    """Each question as text, the answers it takes, and the key, which is not shown."""
    change = lambda c: f"Fiscal {c['fiscal_year']} revenue, year ended {c['period_end']}, changed by ${c['change_usd_m']:,.1f} million."
    if name == "labels":
        with (eval_dir / "gold.csv").open(encoding="utf-8") as fh:
            key = {r["id"]: r["verdict"] for r in csv.DictReader(fh)}
        items = map(json.loads, (eval_dir / "items.jsonl").read_text(encoding="utf-8").splitlines())
        return [dict(id=i["id"], text=f"{change(i['change'])}\n\n{i['excerpt']}\n\n{MEANING}", takes=VERDICTS, key=key[i["id"]]) for i in items]
    return [dict(id=r["id"], text=f"{change(r)}\n\n{r['excerpt']}\n\nThe answer: ${r['amount_usd_m']:,.1f} million, because {r['driver']}.\nIt quotes: {r['quote']}\n\nr right   w wrong",
                 takes={"r": "correct", "w": "wrong"}, key=r["kind"]) for r in load("round4", eval_dir)]


def given(name: str, eval_dir: Path) -> dict[str, dict]:
    path = eval_dir / FILES[name][0]
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        return {r["id"]: r for r in csv.DictReader(fh)}


def seal(name: str, eval_dir: Path) -> str:
    """Fits these answers and this key. Change either and the signature stops counting."""
    parts = [(eval_dir / f) for f in FILES[name]]
    return hashlib.sha256(b"".join(p.read_bytes() for p in parts if p.exists())).hexdigest()[:16]


def agreement(name: str, eval_dir: Path) -> dict | None:
    rows, wanted = given(name, eval_dir), questions(name, eval_dir)
    if set(rows) != {q["id"] for q in wanted}:
        return None
    return dict(agreed=str(sum(r["author"] == r["key"] for r in rows.values())), total=str(len(rows)))


def answer(name: str, ask=input, eval_dir: Path = EVAL_DIR) -> bool:
    """Ask what is left. Returns True once every question has an answer. An empty reply stops for today."""
    done, todo = given(name, eval_dir), questions(name, eval_dir)
    for at, q in enumerate(todo, 1):
        if q["id"] in done:
            continue
        print(f"\n{'-' * 72}\n{at} of {len(todo)}. {q['text']}\n")
        reply = ask("  your answer > ").strip().lower()
        if reply not in q["takes"]:
            print(f"Stopped. {len(done)} of {len(todo)} answered and saved.")
            return False
        done[q["id"]] = dict(id=q["id"], author=q["takes"][reply], key=q["key"])
        with (eval_dir / FILES[name][0]).open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(done[i["id"]] for i in todo if i["id"] in done)
    differ = [r for r in done.values() if r["author"] != r["key"]]
    print(f"\nYou and the key agree on {len(todo) - len(differ)} of {len(todo)}.")
    for r in differ:
        print(f"  {r['id']}: you said {r['author']}, the key says {r['key']}")
    return True
