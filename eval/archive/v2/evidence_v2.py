"""Check an AI answer against the passage it cites.

A pass means the quote, the year and the amount hold up. It never means the explanation is true,
and it never authorizes a release. Any case the rules do not recognize is blocked.
"""

from datetime import datetime
import math
import re

DECLINES = ("PARTIAL", "CONTRADICTED", "PERIOD_MISMATCH", "NOT_STATED")
UNIT = {"billion": 1000.0, "million": 1.0, "thousand": 0.001}  # into USD millions
YEAR = re.compile(r"\b20\d\d\b")
DATE = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d{2}\b")
HEAD = re.compile(r"\((millions|thousands|billions) of dollars\) ((?:20[0-9]{2} ){1,4}20[0-9]{2})", re.I)
DIGITS = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
CELL = re.compile(rf"\$?(?:{DIGITS}|\({DIGITS}\))")

# In a sentence, the dollar amount must be attached to a sales word, not merely near one.
SALES = r"(?:total |net )?(?:revenues?|net sales|sales to customers)"
ABOUT = r"(?:approximately |about |roughly |nearly )?"
AMOUNT = rf"\$ ?({DIGITS}) (billion|million|thousand)"
ANY_AMOUNT = re.compile(rf"(?<![\d,.])({DIGITS})\s+(billion|million|thousand)\b", re.I)
BOUND = re.compile(rf"\b{SALES} (?:of|was|were|totaled) {ABOUT}{AMOUNT}\b|{AMOUNT} (?:of|in) {SALES}\b", re.I)

# Ways a true sentence, or a true table row, can still fail to support the answer.
NOT_SALES = re.compile(
    r"\b(?:costs?|expenses?|income|profit|loss(?:es)?|margin|percent|growth|units?|volumes?|deferred|unearned|"
    r"unbilled|backlog|obligations?|receivables?|inter-?segment|inter-?company|eliminations?)\b|%", re.I)
PART_YEAR = re.compile(
    r"\b(?:quarters?|half|interim|year-to-date|Q[1-4]|"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|[1-9]|1[01]) months?|\d{1,2} weeks?)\b", re.I)
FULL_YEAR = re.compile(r"\b5[23] weeks\b", re.I)
HYPOTHETICAL = re.compile(r"\b(?:pro forma|would|expect(?:s|ed)?|forecasts?|projected|guidance|anticipate[sd]?)\b", re.I)
NOT_RECAST = re.compile(
    r"\b(?:not|never) (?:been )?(?:recast|reclassified|restated)\b|\bremains? (?:with)?in continuing\b|"
    r"\bno (?:divestitures?|disposals?|businesses were divested)\b", re.I)
ADDED = re.compile(r"\b(?:acqui\w+|contributed)\b", re.I)
REMOVED = re.compile(r"\b(?:discontinued|divest\w*|dispos\w+|sold|sale of|spin-?off|spun|held[- ]for[- ]sale)\b", re.I)


def render_table(years: list, rows: list, unit: str = "Millions") -> str:
    parts = [f"({unit} of dollars) " + " ".join(map(str, years))]
    for label, values in rows:
        if len(values) != len(years):
            raise ValueError(f"{label}: missing or extra financial column")
        cells = [f"{v:,}" if v >= 0 else f"({-v:,})" for v in values]
        parts.append(" ".join([label, *cells]))
    return " | ".join(parts)


def _number(token: str) -> float:
    """Accountants write negatives in parentheses."""
    value = float(token.strip("$()").replace(",", ""))
    return -value if "(" in token else value


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=0, abs_tol=1e-9)


def _wrong_direction(change: float, context: str) -> bool:
    """A sale cannot raise past revenue, and a purchase cannot lower it."""
    return bool((ADDED if change < 0 else REMOVED).search(context))


def _table_row(line: str, offset: int, quote: str, fy: str, amount: float, change: float, before: str) -> str | None:
    """Require one labelled sales row and the exact cell under the requested year, inside the quote."""
    header = HEAD.fullmatch(line.split("|", 1)[0].strip())
    if not header:
        return "unknown_table_header"
    years = YEAR.findall(header[2])
    if len(set(years)) != len(years) or fy not in years:
        return "period_not_unique"
    start = line.rfind("|", 0, offset) + 1
    stop = line.find("|", offset)
    row = line[start:stop if stop >= 0 else len(line)]
    cells = list(re.finditer(r"\S+", row))[-len(years):]
    if len(cells) != len(years) or any(not CELL.fullmatch(c[0]) for c in cells):
        return "invalid_table_layout"
    label = row[:cells[0].start()]
    if re.search(r"[0-9$]|(?:^|\s)[,–—-](?:\s|$)", label):
        return "invalid_table_layout"  # an extra cell slid into the label
    if not re.search(SALES + r"\s*$", label, re.I) or not re.search(SALES, quote, re.I) or NOT_SALES.search(label):
        return "metric_not_revenue"
    if _wrong_direction(change, label):
        return "direction"
    if change < 0 and not REMOVED.search(before + label):
        return "no_removed_business"
    cell = cells[years.index(fy)]
    if not offset <= start + cell.start() < start + cell.end() <= offset + len(quote):
        return "amount_not_in_quote"
    if not _same(_number(cell[0]) * UNIT[header[1].lower()[:-1]], amount):
        return "column_amount_mismatch"
    return None


def _sentence(text: str, start: int, stop: int) -> str:
    """Widen the quote to its full sentence, so trimming cannot hide a qualifier."""
    end = text.find(". ", stop)
    return text[text.rfind(". ", 0, start) + 1:end + 1 if end >= 0 else len(text)]


def _narrative(line: str, offset: int, quote: str, fy: str, end: str, amount: float, change: float) -> str | None:
    """Require one dollar amount, attached to a sales word, for one full fiscal year."""
    sentence = _sentence(line, offset, offset + len(quote))
    if len(ANY_AMOUNT.findall(quote)) != 1:
        return "ambiguous_or_missing_amount"
    bound = BOUND.search(quote)
    if not bound:
        return "metric_not_revenue"
    if set(YEAR.findall(quote)) != {fy}:
        return "period_not_unique"
    try:
        dates = {datetime.strptime(s, "%B %d, %Y").date().isoformat() for s in DATE.findall(quote)}
    except ValueError:
        return "invalid_date"
    if dates and dates != {end}:
        return "period_end_mismatch"
    if PART_YEAR.search(FULL_YEAR.sub("", sentence)):
        return "partial_period"
    if HYPOTHETICAL.search(sentence):
        return "hypothetical"
    if NOT_RECAST.search(line):
        return "not_recast"
    if _wrong_direction(change, sentence):
        return "direction"
    digits, unit = [g for g in bound.groups() if g]
    if not _same(_number(digits) * UNIT[unit.lower()], amount):
        return "amount_not_in_quote"
    return None


def check(item: dict, answer: dict) -> dict:
    """Return a state, a reason and four lights. The fourth light, cause, is never lit by code."""
    lights = {"text": "FAIL", "period": "FAIL", "amount": "FAIL", "cause": "NEEDS_HUMAN"}

    def result(state, reason=None):
        return {"state": state, "reason": reason, "lights": lights}

    if not isinstance(answer, dict) or "verdict" not in answer:
        return result("BLOCKED", "INVALID_JSON")
    if answer.get("id") != item["id"]:
        return result("BLOCKED", "id_mismatch")
    if answer["verdict"] in DECLINES:
        return result("MODEL_DECLINED", answer["verdict"])
    if answer["verdict"] != "SUPPORTED":
        return result("BLOCKED", "INVALID_JSON")

    excerpt, quote = item["excerpt"], answer.get("quote")
    amount, change = answer.get("amount_usd_m"), item["change"]["change_usd_m"]
    fy = str(item["change"]["fiscal_year"])
    if not isinstance(quote, str) or not quote.strip() or quote not in excerpt:
        return result("BLOCKED", "quote_not_found")
    if "|" in quote or "\n" in quote:
        return result("BLOCKED", "multi_row_quote")
    if excerpt.count(quote) != 1:
        return result("BLOCKED", "ambiguous_quote")
    lights["text"] = "PASS"
    if str(answer.get("period_label")) != fy:
        return result("BLOCKED", "period_label_mismatch")
    if type(amount) not in (int, float) or not 0 < amount < math.inf or not change:
        return result("BLOCKED", "invalid_amount")

    pos = excerpt.index(quote)
    line_start = excerpt.rfind("\n", 0, pos) + 1
    line = excerpt[line_start:].split("\n", 1)[0]
    offset = pos - line_start
    if "|" in line:
        reason = _table_row(line, offset, quote, fy, amount, change, excerpt[:line_start])
    else:
        reason = _narrative(line, offset, quote, fy, item["change"]["period_end"], amount, change)
    if reason:
        return result("BLOCKED", reason)
    lights["period"] = "PASS"
    gap = abs(abs(change) - amount) / abs(change)
    if gap <= 0.005:
        lights["amount"] = "PASS"
        return result("PASS_TO_HUMAN")
    if gap <= 0.015 and re.search(r"approximately|billion", quote, re.I):
        lights["amount"] = "APPROXIMATE"
        return result("APPROXIMATE")
    return result("BLOCKED", "delta_mismatch")
