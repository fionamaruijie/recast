"""Stream one issuer's SEC companyfacts file at a time into SQLite."""

from datetime import date
import json
from pathlib import Path
import re
import sqlite3
import time

from engine.config import ALLOWED_FORMS, AS_OF, CANDIDATES, DB_PATH, DISCONTINUED_TAGS, KEEP_TAGS, MIN_FILED
from engine.pool import facts_path, load_lineage

ANNUAL_FRAME = re.compile(r"CY\d{4}")


def _entries(us_gaap: dict, tags: tuple) -> list[tuple[str, dict]]:
    """Dated USD facts inside the study window."""
    found = []
    for tag in tags:
        for item in us_gaap.get(tag, {}).get("units", {}).get("USD", []):
            complete = all(item.get(k) for k in ("start", "end", "filed", "form", "accn")) and item.get("val") is not None
            if complete and MIN_FILED <= item["filed"] <= AS_OF and item["form"] in ALLOWED_FORMS:
                found.append((tag, item))
    return found


def _days(item: dict) -> int:
    return (date.fromisoformat(item["end"]) - date.fromisoformat(item["start"])).days + 1


def read_us_gaap(cik: int, path: Path | None = None) -> dict:
    path = path or facts_path(cik)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if int(payload.get("cik") or 0) != cik:
        raise ValueError(f"CIK mismatch in {path.name}: expected {cik}")
    return payload["facts"].get("us-gaap", {})


def fact_rows(eid: int, cik: int, us_gaap: dict) -> list[tuple]:
    return [(eid, cik, tag, i["start"], i["end"], _days(i), float(i["val"]), i["accn"], i["form"], i["filed"])
            for tag, i in _entries(us_gaap, KEEP_TAGS)]


def sec_latest_rows(eid: int, cik: int, us_gaap: dict) -> list[tuple]:
    """The SEC marks, in "frame", the one fact per tag and year that its public frames API returns."""
    return [(eid, cik, tag, i["start"], i["end"], float(i["val"]), i["accn"])
            for tag, i in _entries(us_gaap, CANDIDATES)
            if ANNUAL_FRAME.fullmatch(i.get("frame") or "") and 350 <= _days(i) <= 380]


def discontinued_rows(eid: int, us_gaap: dict) -> set[tuple]:
    return {(eid, i["accn"], i["start"], i["end"])
            for _, i in _entries(us_gaap, DISCONTINUED_TAGS) if i["val"] and 350 <= _days(i) <= 380}


def extract_issuer_facts(eid: int, cik: int, custom_path: Path | None = None) -> list[tuple]:
    return fact_rows(eid, cik, read_us_gaap(cik, custom_path))


def load_issuer(conn: sqlite3.Connection, eid: int, cik: int, path: Path | None = None) -> int:
    us_gaap = read_us_gaap(cik, path)
    rows = fact_rows(eid, cik, us_gaap)
    conn.executemany(
        """INSERT INTO facts(eid, cik, tag, start, "end", days, val, accn, form, filed)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", rows)
    conn.executemany("INSERT INTO sec_latest VALUES (?, ?, ?, ?, ?, ?, ?)", sec_latest_rows(eid, cik, us_gaap))
    conn.executemany("INSERT OR IGNORE INTO discontinued VALUES (?, ?, ?, ?)", sorted(discontinued_rows(eid, us_gaap)))
    return len(rows)


def load_all_facts(conn: sqlite3.Connection) -> int:
    t0 = time.monotonic()
    _, _, eid_ciks = load_lineage()
    issuer_eids = [r[0] for r in conn.execute("SELECT eid FROM issuers ORDER BY eid")]
    for table in ("facts", "sec_latest", "discontinued"):
        conn.execute(f"DELETE FROM {table}")
    total_rows = sum(load_issuer(conn, eid, cik) for eid in issuer_eids for cik in eid_ciks.get(eid, [eid]))
    conn.commit()
    print(f"[load] {total_rows:,} fact rows across {len(issuer_eids)} issuers in {time.monotonic() - t0:.2f}s")
    return total_rows


def main() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        load_all_facts(conn)


if __name__ == "__main__":
    main()
