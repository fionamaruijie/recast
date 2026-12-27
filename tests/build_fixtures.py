"""Cut small offline fixtures (under 1 MB) from the SEC cache. Running this must reproduce the checked-in files."""

import csv
import html
import json
import re
import shutil

from engine.config import CACHE_DIR, DATA_DIR, DISCONTINUED_TAGS, KEEP_TAGS, MIN_FILED, ROOT
from engine.pages import _Tables, ledger, note_path
from engine.pool import load_lineage

FIXTURES = ROOT / "tests" / "fixtures"
FORMS = ("10-K", "10-K/A", "10-KT", "8-K")
KEYS = ("start", "end", "val", "accn", "form", "filed", "fp", "frame")


def trim(cik: int) -> dict:
    """One company's revenue facts, its proof lines and nothing else."""
    raw = json.loads((CACHE_DIR / "companyfacts" / f"CIK{cik:010d}.json").read_text(encoding="utf-8"))
    concepts = {}
    for tag in sorted({*KEEP_TAGS, *DISCONTINUED_TAGS}):
        entries = raw.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])
        kept = [{k: e[k] for k in KEYS if k in e} for e in entries if e.get("start") and e["filed"] >= MIN_FILED and e["form"] in FORMS]
        if kept:
            concepts[tag] = {"units": {"USD": kept}}
    return {"cik": raw["cik"], "entityName": raw.get("entityName", ""), "facts": {"us-gaap": concepts}}


def trimmed(page: str, rows: set[str], say: str) -> str:
    """The sentence a case quotes and the tables that hold its rows, as plain cells. Spans are kept, because the column
    a figure belongs to is the whole point."""
    out = []
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())
    for part in filter(None, say.split(" … ")):
        at = text.index(part)
        out.append(f"<p>{html.escape(text[max(0, at - 240):at + len(part) + 240])}</p>")
    for table in _Tables(page).tables:
        clean = [[(" ".join(c["text"].split()), c["cols"], c["rows"]) for c in row] for row in table["rows"]]
        if len(clean) < 3 or not any(text in rows for row in clean for text, _, _ in row):
            continue
        out.append("<table>")
        for row in clean:
            cells = "".join("<td" + (f' colspan="{cols}"' if cols > 1 else "") + (f' rowspan="{high}"' if high > 1 else "") + f">{html.escape(text)}</td>"
                            for text, cols, high in row)
            out.append(f"<tr>{cells}</tr>")
        out.append("</table>")
    return "\n".join(out) + "\n"


def note_fixtures() -> None:
    proofs = json.loads((DATA_DIR / "case_evidence.json").read_text(encoding="utf-8")).values()
    wanted = {}
    for proof in proofs:
        if proof["url"].endswith(".htm"):
            wanted.setdefault(proof["url"], [set(), ""])[1] = proof.get("say", "")
            wanted[proof["url"]][0].update(r["row"] for r in proof.get("rows", []))
    for e in ledger():
        if e["used_in"].startswith("case "):
            wanted.setdefault(e["page"], [set(), ""])[0].add(e["row"])
    for url, (rows, say) in wanted.items():
        source, target = note_path(url), note_path(url, FIXTURES)
        if source.exists():
            target.write_text(trimmed(source.read_text(encoding="utf-8"), rows, say), encoding="utf-8")
        elif not target.exists():
            raise SystemExit(f"{url} is in neither the cache nor the fixtures. Run make fetch.")


def main() -> None:
    _, _, lineage = load_lineage()
    with (FIXTURES / "issuers.csv").open(encoding="utf-8") as fh:
        eids = [int(r["eid"]) for r in csv.DictReader(fh)]
    for eid in eids:
        for cik in lineage.get(eid, [eid]):
            path = FIXTURES / "companyfacts" / f"CIK{cik:010d}.json"
            path.write_text(json.dumps(trim(cik), separators=(",", ":")) + "\n", encoding="utf-8")
    (FIXTURES / "notes").mkdir(exist_ok=True)
    note_fixtures()
    shutil.copyfile(DATA_DIR / "face_anchor.csv", FIXTURES / "face_anchor.csv")
    size = sum(p.stat().st_size for p in FIXTURES.rglob("*") if p.is_file())
    if size > 1_000_000:
        raise SystemExit(f"Fixtures are {size:,} bytes, over the 1 MB limit.")
    print(f"[fixtures] {size:,} bytes")


if __name__ == "__main__":
    main()
