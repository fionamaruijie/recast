"""Read one amount off an SEC page the way a person does: find the row, find the column, keep the unit and the sign."""

import csv
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
import re

from engine.config import CACHE_DIR, DATA_DIR

SCALE = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
PRINTED = re.compile(r"\$? ?\(?(\d[\d,]*(?:\.\d+)?)\)?")
FOOTNOTE = re.compile(r" ?\((?:[a-z]|\d)\)$")


class _Tables(HTMLParser):
    """Every table on the page. A cell remembers how many columns and rows it covers."""

    def __init__(self, page: str):
        super().__init__(convert_charrefs=True)
        self.tables, self._open = [], []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._open.append(dict(rows=[], cell=None))
            self.tables.append(self._open[-1])
        elif self._open and tag == "tr":
            self._open[-1]["rows"].append([])
        elif self._open and tag in ("td", "th") and self._open[-1]["rows"]:
            span = {k: int(v) for k, v in attrs if k in ("colspan", "rowspan") and (v or "").isdigit()}
            self._open[-1]["cell"] = dict(text="", cols=span.get("colspan", 1), rows=span.get("rowspan", 1))
            self._open[-1]["rows"][-1].append(self._open[-1]["cell"])

    def handle_endtag(self, tag):
        if tag == "table" and self._open:
            self._open.pop()
        elif tag in ("td", "th") and self._open:
            self._open[-1]["cell"] = None

    def handle_data(self, data):
        if self._open and self._open[-1]["cell"] is not None:
            self._open[-1]["cell"]["text"] += " " + data


def grids(page: str) -> list[list[dict]]:
    """Lay each table out square by square, so a figure and its heading share a column number."""
    out = []
    for table in _Tables(page).tables:
        grid, held = [], {}
        for cells in table["rows"]:
            row, at = {}, 0
            for cell in cells:
                while at in held:
                    row[at] = held[at][1]
                    held[at] = (held[at][0] - 1, held[at][1])
                    if not held[at][0]:
                        del held[at]
                    at += 1
                cell["text"] = " ".join(cell["text"].split())
                for _ in range(cell["cols"]):
                    row[at] = cell
                    if cell["rows"] > 1:
                        held[at] = (cell["rows"] - 1, cell)
                    at += 1
            grid.append(row)
        out.append(grid)
    return out


def _unit(headings: list[str]) -> int | None:
    """SEC pages say "USD ($) $ in Millions" and mean dollars when only "USD ($)" stands there. Notes say "(in thousands)"."""
    for text in headings:
        if "USD ($)" in text:
            found = re.search(r"\$ in (thousand|million|billion)s", text, re.I)
            return SCALE[found[1].lower()] if found else 1
    for text in headings:
        if found := re.search(r"\b(thousand|million|billion)s\b", text, re.I):
            return SCALE[found[1].lower()]
    return None


def read(page: str, row: str, column: list[str], under: str = "") -> tuple[str, int | None]:
    """The figure where this row meets this column, as printed, and the unit the table states.

    The row label has to match in full. Every heading has to stand above the figure, or above the row labels for
    tables that print their period there. A statement prints the whole company first, so a repeated row is read at
    its first place unless `under` names the heading it belongs to.
    """
    for grid in grids(page):
        started = not under
        for at, cells in enumerate(grid):
            label = next((c["text"] for c in cells.values() if c["text"]), "")
            if not started:
                started = label == under
                continue
            if label != row:
                continue
            above = lambda col: {FOOTNOTE.sub("", r[col]["text"]) for r in grid[:at] if col in r}
            at_left = above(0)
            shown = []
            for col, cell in cells.items():
                here = above(col)
                if col and here & set(column) and all(h in here or h in at_left for h in column) and cell not in shown:
                    shown.append(cell)
            printed = "".join(c["text"] for c in shown).replace("$ ", "$")
            if printed:
                if not (PRINTED.fullmatch(printed) or printed in ("—", "$—")):
                    raise ValueError(f"{row}, {column}: more than one figure fits, {printed}")
                titles = [c["text"] for r in grid[:at] for c in r.values()]
                return printed, _unit(titles)
    raise ValueError(f"No figure in the row {row!r} under {column}")


def dollars(printed: str, unit: int) -> float:
    """Accountants write negatives in parentheses and nothing as a dash."""
    found = PRINTED.fullmatch(printed)
    value = float(Decimal(found[1].replace(",", "")) * unit) if found else 0.0
    return -value if "(" in printed else value


def ledger(path: Path | None = None) -> list[dict]:
    """Every amount this study quotes from an SEC page, with the exact place it was read."""
    with (path or DATA_DIR / "source_check.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def disagreement(entry: dict, page: str) -> str:
    """Empty when the page still prints this amount in this row, column, unit and sign. Otherwise what is wrong."""
    where = f"{entry['ticker']} {entry['fiscal_year_end']} {entry['amount']}"
    try:
        printed, unit = read(page, entry["row"], entry["column"].split(" / "), entry["under"])
    except ValueError as problem:
        return f"{where}: {problem}"
    if unit is None:  # one table leaves its unit out, and the ledger says so
        unit = next(v for k, v in SCALE.items() if k in entry["unit"]) if entry["unit"].startswith("not printed") else 0
    if printed != entry["printed_as"] or dollars(printed, unit) != float(entry["usd"]):
        return f"{where}: the page prints {printed} in units of {unit:,}, the ledger says {entry['printed_as']}"
    return ""


def note_path(url: str, cache: Path = CACHE_DIR) -> Path:
    """https://www.sec.gov/Archives/edgar/data/10795/000001079526000039/R9.htm -> notes/0000010795-26-000039_R9.htm"""
    folder, name = url.rsplit("/", 2)[-2:]
    return cache / "notes" / f"{folder[:10]}-{folder[10:12]}-{folder[12:]}_{name}"
