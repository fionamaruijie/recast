"""Build in memory first, so missing evidence cannot replace the last good database."""

import argparse
import csv
import json
import os
import sqlite3

from engine.anchor import load_face_anchors, run_arithmetic_anchors
from engine.build_site import build_payload, render_site
from engine.config import CACHE_DIR, DATA_DIR, DB_PATH, DIST_DIR, EVAL_DIR, ROOT
from engine.fetch import fetch_batch
from engine.load import load_all_facts, load_issuer
from engine.pages import ledger, note_path
from engine.pool import build_pool, load_lineage

FIXTURES = ROOT / "tests" / "fixtures"


def load_demo(conn: sqlite3.Connection) -> None:
    conn.executescript((ROOT / "sql/schema.sql").read_text())
    _, _, lineage = load_lineage()
    with (FIXTURES / "issuers.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            eid = int(row["eid"])
            conn.execute("INSERT INTO issuers(eid,ticker,name,sic,source) VALUES (?,?,?,?,'POOL')",
                         (eid, row["ticker"], row["name"], row["sic"]))
            for cik in lineage.get(eid, [eid]):
                load_issuer(conn, eid, cik, FIXTURES / "companyfacts" / f"CIK{cik:010d}.json")
    conn.commit()


def reconcile(conn: sqlite3.Connection, face_csv) -> None:
    run_arithmetic_anchors(conn)
    load_face_anchors(conn, face_csv)
    for name in ("reconcile.sql", "quarters.sql", "replicate.sql"):
        conn.executescript((ROOT / "sql" / name).read_text())
    if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise ValueError("SQLite integrity check failed")


def pages_needed() -> list[str]:
    """Every SEC page that the build or the tests read offline: the notes behind the cases and the evaluation questions."""
    proofs = json.loads((DATA_DIR / "case_evidence.json").read_text(encoding="utf-8")).values()
    items = map(json.loads, (EVAL_DIR / "items.jsonl").read_text(encoding="utf-8").splitlines())
    return sorted({p["url"] for p in proofs if p["url"].endswith(".htm")} | {i["excerpt_url"] for i in items if i["kind"] == "real"}
                  | {e["page"] for e in ledger() if e["used_in"].startswith("case ")})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="Offline trimmed filings, written to demo/ and demo.db")
    parser.add_argument("--fetch", action="store_true", help="Fill the SEC cache")
    parser.add_argument("--pages", action="store_true", help="Write the pages again from facts.db, after signing. Needs no SEC files")
    args = parser.parse_args()
    if args.pages:
        if not DB_PATH.exists():
            raise SystemExit("facts.db is not here yet. Run make fetch, then make all.")
        with sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True) as saved:
            print(f"[pages] {render_site(build_payload(saved), DIST_DIR)} pages in {DIST_DIR.name}/")
        return
    conn = sqlite3.connect(":memory:")
    if args.fetch:
        build_pool(conn, do_fetch=True)
        fetch_batch([(url, note_path(url)) for url in pages_needed()])
        return
    if args.demo:
        load_demo(conn)
    else:
        build_pool(conn, do_fetch=False)
        load_all_facts(conn)
    reconcile(conn, (FIXTURES if args.demo else DATA_DIR) / "face_anchor.csv")
    payload = build_payload(conn, cache=FIXTURES if args.demo else CACHE_DIR)
    target = ROOT / "demo.db" if args.demo else DB_PATH
    fresh = target.with_suffix(".tmp")
    with sqlite3.connect(fresh) as disk:
        conn.backup(disk)
    disk.close()
    os.replace(fresh, target)  # a new file each time, so two builds from one cache are the same bytes
    out = ROOT / "demo" if args.demo else DIST_DIR
    pages = render_site(payload, out)
    print(f"[build] {target.name} · {payload['sample']} · {pages} pages in {out.name}/")


if __name__ == "__main__":
    main()
