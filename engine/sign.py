"""Sign a case: make sign CASE=bdx. The two sets of evaluation questions, labels and blind, work the same way.

You read the SEC page and type what it prints before this program shows what it has. If the two differ, nothing is
signed. The seal written beside your initials fits only the data you looked at, so a later change undoes the signature.
"""

import csv
from datetime import date
import sqlite3
import sys

from engine.cases import build_cases, to_read
from engine.config import DATA_DIR, DB_PATH, EVAL_DIR
from eval import human


def same(typed: str, printed: str) -> bool:
    plain = lambda text: text.replace("$", "").replace(",", "").replace(" ", "")
    return plain(typed) == plain(printed)


def rewrite(name: str, change) -> None:
    path = DATA_DIR / name
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        change(row)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def review(conn: sqlite3.Connection, name: str, ask=input) -> bool:
    case = next(c for c in build_cases(conn) if c["id"] == name)
    print(f"\n{case['title']}\n{case['summary']}\n\nOpen each page and type the figure exactly as printed, with parentheses if it has them.")
    for e in to_read(conn, case):
        under = f"\n  under    {e['under']}" if e["under"] else ""
        print(f"\n  {e['page']}{under}\n  row      {e['row']}\n  column   {e['column']}")
        typed = ask("  you read > ")
        if not same(typed, e["printed_as"]):
            print(f"\nYou read {typed!r} and the file says {e['printed_as']!r}. One of them is wrong. Nothing was signed.")
            return False
    print("\nEvery figure matches. " + case["open"] + "\n")
    with (DATA_DIR / "reviewer_notes.csv").open(encoding="utf-8") as fh:
        questions = [r["question"] for r in csv.DictReader(fh) if r["item"] == name]
    answers = {q: ask(f"{q}\n  > ").strip() for q in questions}
    by = ask("Your initials: ").strip()
    if not by or not all(answers.values()):
        print("Every question needs an answer in your own words, and the signature needs initials. Nothing was signed.")
        return False
    rewrite("reviewer_notes.csv", lambda r: r.update(answer=answers[r["question"]]) if r["item"] == name else None)
    rewrite("signoff.csv", lambda r: r.update(signed_by=by, signed_on=date.today().isoformat(), seal=case["seal"]) if r["item"] == name else None)
    print("Signed. Run make pages to put it on the site.")
    return True


def review_questions(name: str, ask=input, eval_dir=EVAL_DIR) -> bool:
    if not human.answer(name, ask, eval_dir):
        return False
    by = ask("Your initials: ").strip()
    if by:
        rewrite("signoff.csv", lambda r: r.update(signed_by=by, signed_on=date.today().isoformat(), seal=human.seal(name, eval_dir)) if r["item"] == name else None)
        print("Signed. Run make pages to put it on the site.")
    return bool(by)


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1]:
        sys.exit("Usage: make sign CASE=bdx")
    if not sys.stdin.isatty():
        sys.exit("Signing needs a person at a terminal.")
    if sys.argv[1] in human.FILES:
        sys.exit(not review_questions(sys.argv[1]))
    with sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True) as conn:
        sys.exit(not review(conn, sys.argv[1]))


if __name__ == "__main__":
    main()
