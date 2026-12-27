"""Arithmetic total-revenue anchor verification and manual face overrides."""

import csv
from pathlib import Path
import sqlite3
from typing import NamedTuple

from engine.config import CANDIDATES, COST_LINES, DATA_DIR, DB_PATH, RULES


class Proof(NamedTuple):
    tag: str | None
    val: float | None
    status: str
    rule: str | None
    tags: tuple[str, ...] = ()
    residual: float | None = None


def decide(facts: dict[str, float]) -> Proof:
    """Test one period. Equal amounts prove a value, never the identity of a future row."""
    candidates = [t for t in CANDIDATES if t in facts]
    if not candidates:
        return Proof(None, None, "NO_TAG", None)
    hits = []
    tried = False
    for rule in RULES:
        if not all(t in facts for t in rule):
            continue
        if rule == ("OperatingExpenses", "OperatingIncomeLoss") and COST_LINES & facts.keys():
            continue
        tried = True
        total = sum(facts[t] for t in rule)
        for tag in candidates:
            residual = abs(total - facts[tag])
            if residual <= max(2_000_000, abs(facts[tag]) * 0.0005):
                hits.append((residual, tag, "+".join(rule)))
    if not hits:
        return Proof(None, None, "MISMATCH" if tried else "NO_IDENTITY", None)
    tags = tuple(dict.fromkeys(t for _, t, _ in hits))
    if len({facts[t] for t in tags}) > 1:
        return Proof(None, None, "DUAL_BASIS", None, tags)
    residual, tag, rule_name = min(hits, key=lambda hit: hit[0])
    return Proof(tag, facts[tag], "VERIFIED", rule_name, tags, residual)


def comparative_tag(own: Proof, facts: dict[str, float]) -> tuple[str | None, str]:
    proof = decide(facts)
    if proof.status == "VERIFIED":
        return proof.tag, "VERIFIED"
    # Absence of an available identity is different from arithmetic contradicting the row.
    if proof.status == "NO_IDENTITY" and own.tag in facts:
        if all(t in facts and facts[t] == facts[own.tag] for t in own.tags):
            return own.tag, "CARRIED"
        return None, "AMBIGUOUS"
    return None, proof.status


def run_arithmetic_anchors(conn: sqlite3.Connection) -> tuple[int, int]:
    for table in ("anchors", "annual_proofs", "period_anchors"):
        conn.execute(f"DELETE FROM {table}")
    filings = conn.execute(
        """SELECT eid, accn, MAX(form), MAX(filed)
           FROM facts
           WHERE form IN ('10-K', '10-K/A', '10-KT') AND days BETWEEN 350 AND 380
           GROUP BY eid, accn"""
    ).fetchall()
    verified_count = 0
    for eid, accn, form, filed in filings:
        periods = {}
        conflicts = set()
        for start, end, tag, lo, hi in conn.execute(
            """SELECT start, "end", tag, MIN(val), MAX(val)
               FROM facts WHERE eid=? AND accn=? AND days BETWEEN 350 AND 380
               GROUP BY start, "end", tag""", (eid, accn)
        ):
            facts = periods.setdefault((end, start), {})
            if lo == hi:
                facts[tag] = lo
            else:
                conflicts.add((end, start))

        own_key = max(periods)
        own = decide(periods[own_key])
        if own_key in conflicts:
            own = Proof(None, None, "CONFLICT", None)
        conn.execute(
            """INSERT INTO anchors (eid, accn, form, filed, fy_end, tag, val, status, rule, basis)
               VALUES (?,?,?,?,?,?,?,?,?,'')""",
            (eid, accn, form, filed, own_key[0], own.tag, own.val, own.status, own.rule),
        )
        if own.status != "VERIFIED":
            continue
        verified_count += 1
        closure = "EXACT" if own.residual <= 1_000_000 else "TOLERANCE"
        conn.execute("INSERT INTO annual_proofs VALUES (?,?,?,?,?)",
                     (eid, accn, own.residual, closure, ",".join(own.tags)))
        for (end, start), facts in periods.items():
            if (end, start) in conflicts:
                tag, status = None, "CONFLICT"
            elif (end, start) == own_key:
                tag, status = own.tag, own.status
            else:
                tag, status = comparative_tag(own, facts)
            conn.execute("INSERT INTO period_anchors VALUES (?,?,?,?,?,?)",
                         (eid, accn, start, end, tag, status))
    conn.commit()
    print(f"[anchor] filings={len(filings)} arithmetic_verified={verified_count}")
    return len(filings), verified_count


def load_face_anchors(conn: sqlite3.Connection, csv_path: Path | None = None) -> int:
    path = csv_path or (DATA_DIR / "face_anchor.csv")
    if not path.exists():
        return 0
    applied = 0
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if not (row.get("checked_by") or "").strip():
                continue
            eid = int(row["eid"])
            accn = row["accn"].strip()
            tag = row["tag"].strip()
            value_usd = float(row["value_usd"])
            basis = (row.get("basis") or "").strip()

            existing = conn.execute(
                "SELECT fy_end FROM anchors WHERE eid = ? AND accn = ?",
                (eid, accn),
            ).fetchone()
            if existing is None:
                raise ValueError(f"face_anchor target missing from anchors: eid={eid}, accn={accn}")
            fy_end = existing[0]

            fact_match = conn.execute(
                """SELECT val FROM facts
                   WHERE eid = ? AND accn = ? AND tag = ? AND "end" = ?
                     AND days BETWEEN 350 AND 380""",
                (eid, accn, tag, fy_end),
            ).fetchall()
            distinct_vals = {r[0] for r in fact_match}
            if distinct_vals != {value_usd}:
                raise ValueError(
                    f"face_anchor value mismatch for eid={eid}, accn={accn}, tag={tag}: "
                    f"expected {value_usd}, found {distinct_vals}"
                )

            conn.execute(
                """UPDATE anchors
                   SET tag = ?, val = ?, status = 'VERIFIED', rule = 'FACE', basis = ?
                   WHERE eid = ? AND accn = ?""",
                (tag, value_usd, basis, eid, accn),
            )
            applied += 1
    conn.commit()
    print(f"[anchor] applied {applied} verified FACE anchor rows")
    return applied


def main() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        run_arithmetic_anchors(conn)
        load_face_anchors(conn)


if __name__ == "__main__":
    main()
