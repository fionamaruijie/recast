"""Read every quoted amount again on the live SEC site, and ask the SEC's data service about every large error again.

Nothing comes from the cache. Each page is downloaded now, and the figure has to stand in the row, the column, the unit
and with the sign that data/source_check.csv records. Needs the network and SEC_CONTACT. It changes nothing in data/.
"""

import csv
import json
import sys

from engine.config import CACHE_DIR, DATA_DIR
from engine.fetch import fetch_batch
from engine.pages import disagreement, ledger, note_path

LIVE = CACHE_DIR / "live"


def statements(entries: list[dict]) -> list[str]:
    fetch_batch(sorted({(e["page"], note_path(e["page"], LIVE)) for e in entries}), fresh=True)
    found = (disagreement(e, note_path(e["page"], LIVE).read_text(encoding="utf-8", errors="ignore")) for e in entries)
    return [problem for problem in found if problem]


def feed(rows: list[dict]) -> list[str]:
    """One frame holds one calendar period for every company. A blank answer means the frame has no figure for that fiscal year."""
    path = lambda tag, frame: LIVE / f"{tag}_{frame}.json"
    asked = {(r["tag"], r[f]) for r in rows for f in ("frame", "prior_frame") if r[f] != "none"}
    fetch_batch(sorted((f"https://data.sec.gov/api/xbrl/frames/us-gaap/{t}/USD/{f}.json", path(t, f)) for t, f in asked), fresh=True)
    held = {(t, f): {d["cik"]: d["val"] for d in json.loads(path(t, f).read_text(encoding="utf-8"))["data"]} for t, f in asked}
    changed = []
    for r in rows:
        now = [str(held.get((r["tag"], r[f]), {}).get(int(r["cik"]), "")) for f in ("frame", "prior_frame")]
        if now != [r["returned_usd"], r["returned_prior_usd"]]:
            changed.append(f"{r['ticker']} {r['fiscal_year_end']}: the service now returns {now}")
    return changed


def main() -> None:
    entries = ledger()
    with (DATA_DIR / "sec_feed_check.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    problems = statements(entries) + feed(rows)
    print("\n".join(problems) or f"{len(entries)} amounts on {len({e['page'] for e in entries})} pages and {len(rows)} answers from the data service, all as recorded.")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
