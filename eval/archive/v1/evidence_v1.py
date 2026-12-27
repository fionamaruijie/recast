"""Check a claimed amount against one quoted row or one narrative span. Never authorize release."""

from datetime import datetime
import math
import re

YEAR = re.compile(r"\b20\d\d\b")
UNIT = {"billion": 1000.0, "million": 1.0, "thousand": 0.001}
HEAD = re.compile(r"\((millions|thousands|billions) of dollars\) ((?:20[0-9]{2} ){1,4}20[0-9]{2})", re.I)
DIGITS = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
CELL = re.compile(rf"\$?(?:{DIGITS}|\({DIGITS}\))")
DATE = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d{2}\b")
MONEY = re.compile(rf"(?<![\d,.])\$?({DIGITS})\s+(billion|million|thousand)\b", re.I)
REVENUE = re.compile(r"\b(?:revenues?|net sales|sales to customers)\b", re.I)
DECLINES = ("PARTIAL", "CONTRADICTED", "PERIOD_MISMATCH", "NOT_STATED")


def render_table(years: list, rows: list, unit: str = "Millions") -> str:
    parts = [f"({unit} of dollars) " + " ".join(map(str, years))]
    for label, values in rows:
        if len(values) != len(years):
            raise ValueError(f"{label}: missing or extra financial column")
        cells = [f"{v:,}" if v >= 0 else f"({-v:,})" for v in values]
        parts.append(" ".join([label, *cells]))
    return " | ".join(parts)


def _table_cell(line: str, offset: int, quote: str, fy: str, amount: float) -> str | None:
    """Require a single labelled row and the exact token at the target column, inside the quote."""
    header = HEAD.fullmatch(line.split("|", 1)[0].strip())
    if not header:
        return "unknown_table_header"
    years = YEAR.findall(header[2])
    if len(set(years)) != len(years) or fy not in years:
        return "period_not_unique"
    start = line.rfind("|", 0, offset) + 1
    stop = line.find("|", offset)
    row = line[start:stop if stop >= 0 else len(line)]
    tokens = list(re.finditer(r"\S+", row))
    cells = tokens[-len(years):]
    if len(cells) != len(years) or any(not CELL.fullmatch(c[0]) for c in cells):
        return "invalid_table_layout"
    label = row[:cells[0].start()]
    # Fail closed on extra cells. An unsupported label/layout requires review.
    if re.search(r"[0-9$]|(?:^|\s)[,–—-](?:\s|$)", label):
        return "invalid_table_layout"
    if not REVENUE.search(quote) or not re.search(REVENUE.pattern + r"\s*$", label, re.I):
        return "metric_not_revenue"
    if re.search(r"\b(costs?|expenses?|income|profit)\b", label, re.I):
        return "metric_not_revenue"
    token = cells[years.index(fy)]
    if not offset <= start + token.start() < start + token.end() <= offset + len(quote):
        return "amount_not_in_quote"
    value = float(token[0].strip("$()").replace(",", "")) * UNIT[header[1].lower()[:-1]]
    if not math.isclose(value, amount, rel_tol=0, abs_tol=1e-9):
        return "column_amount_mismatch"
    return None


def _narrative(quote: str, fy: str, end: str, amount: float) -> str | None:
    if not REVENUE.search(quote):
        return "metric_not_revenue"
    if set(YEAR.findall(quote)) != {fy}:
        return "period_not_unique"
    try:
        dates = {datetime.strptime(s, "%B %d, %Y").date().isoformat() for s in DATE.findall(quote)}
    except ValueError:
        return "invalid_date"
    if dates and dates != {end}:
        return "period_end_mismatch"
    amounts = [float(m[1].replace(",", "")) * UNIT[m[2].lower()] for m in MONEY.finditer(quote)]
    if len(amounts) != 1 or not math.isclose(amounts[0], amount, rel_tol=0, abs_tol=1e-9):
        return "ambiguous_or_missing_amount"
    return None


def check(item: dict, answer: dict) -> dict:
    lights = {"text": "FAIL", "period": "FAIL", "amount": "FAIL", "cause": "NEEDS_HUMAN"}

    def result(state, reason=None):
        return {"state": state, "reason": reason, "lights": lights}

    if not isinstance(answer, dict) or "verdict" not in answer:
        return result("BLOCKED", "INVALID_JSON")
    if answer.get("id") != item["id"]:
        return result("BLOCKED", "id_mismatch")
    verdict = answer["verdict"]
    if verdict in DECLINES:
        return result("MODEL_DECLINED", verdict)
    if verdict != "SUPPORTED":
        return result("BLOCKED", "INVALID_JSON")

    ex, q = item["excerpt"], answer.get("quote")
    amount, change = answer.get("amount_usd_m"), item["change"]["change_usd_m"]
    fy = str(item["change"]["fiscal_year"])
    if not isinstance(q, str) or not q.strip() or q not in ex:
        return result("BLOCKED", "quote_not_found")
    if "|" in q or "\n" in q:
        return result("BLOCKED", "multi_row_quote")
    if ex.count(q) != 1:
        return result("BLOCKED", "ambiguous_quote")
    lights["text"] = "PASS"
    if str(answer.get("period_label")) != fy:
        return result("BLOCKED", "period_label_mismatch")
    if type(amount) not in (int, float) or not 0 < amount < math.inf or not change:
        return result("BLOCKED", "invalid_amount")

    pos = ex.index(q)
    line_start = ex.rfind("\n", 0, pos) + 1
    line = ex[line_start:].split("\n", 1)[0]
    if "|" in line:
        reason = _table_cell(line, pos - line_start, q, fy, amount)
    else:
        reason = _narrative(q, fy, item["change"]["period_end"], amount)
        if change < 0 and re.search(r"\b(acquisition|acquired|contributed)\b", line, re.I):
            reason = "direction"
    if reason:
        return result("BLOCKED", reason)
    lights["period"] = "PASS"
    gap = abs(abs(change) - amount) / abs(change)
    if gap <= 0.005:
        lights["amount"] = "PASS"
        return result("PASS_TO_HUMAN")
    if gap <= 0.015 and re.search(r"approximately|billion", q, re.I):
        lights["amount"] = "APPROXIMATE"
        return result("APPROXIMATE")
    return result("BLOCKED", "delta_mismatch")
