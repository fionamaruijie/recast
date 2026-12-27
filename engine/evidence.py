"""Check an AI answer against the passage it cites.

A pass means the quote, the year and the amount hold up. It never means the explanation is true, and it never
authorizes a release. Anything the rules do not recognize is blocked.
"""

from datetime import datetime
import math
import re

DECLINES = ("PARTIAL", "CONTRADICTED", "PERIOD_MISMATCH", "NOT_STATED")
UNIT = {"billion": 1000.0, "million": 1.0, "thousand": 0.001}  # into USD millions
YEAR = re.compile(r"\b20\d\d\b")
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE = re.compile(rf"\b(?:{MONTHS}) \d{{1,2}}, 20\d\d\b")
HEAD = re.compile(r"\((millions|thousands|billions) of dollars\) ((?:20[0-9]{2} ){1,4}20[0-9]{2})", re.I)
DIGITS = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
CELL = re.compile(rf"\$?(?:{DIGITS}|\({DIGITS}\))")
AMOUNT = re.compile(rf"(?<![\d,.])\$ ?({DIGITS}) (billion|million|thousand)\b", re.I)

# What a number can be attached to. Everything that only sounds like a year's sales comes first, so it is matched first.
SALES = r"(?:(?:total|net|operating|consolidated|external|reported) )*(?:revenues?|sales)(?: to (?:(?:external|outside|third-party|unaffiliated) )?customers)?"
OTHER = (r"(?:deferred|unearned|unbilled|inter-?segment|inter-?company|internal|annuali[sz]ed|incremental) (?:net )?(?:revenues?|sales)|"
         r"(?:costs?|expenses?) of (?:\w+ ){0,3}(?:sold|sales|revenues?)|"
         rf"{SALES} (?:growth|backlog|proceeds|commitments?|expenses?|and marketing|tax(?:es)?|price|force|returns|allowances|volumes?)|"
         r"\w*(?:income|profit|loss(?:es)?|earnings|EBITDA|margin|expenses?|costs?|charges?|impairments?|proceeds|cash|price|consideration|debt|"
         r"notes|assets|liabilities|receivables?|backlog|obligations?|orders|bookings|goodwill|gains?|tax(?:es)?|depreciation|dividends?)")
METRIC = re.compile(rf"\b(?:(?P<other>{OTHER})|(?P<sales>{SALES}))\b", re.I)
# Words allowed to stand between "net sales" and its amount. A verb such as "sold for" breaks the link.
LINK = re.compile(rf"(?:[\s,()]|\b(?:of|for|from|in|at|the|its|our|that|this|these|those|business(?:es)?|segment|division|unit|subsidiary|operations|company|"
                  rf"included|reported|presented|within|as|discontinued|fiscal|full|calendar|years?|ended|weeks|were|was|had|been|are|totall?ed|amounted|to|by|both|and|"
                  rf"approximately|about|roughly|nearly|{MONTHS}|\d{{1,4}}|(?-i:[A-Z][\w&.'-]*))\b)*", re.I)

# Ways a true sentence, or a true table row, can still fail to support the answer.
NOT_SALES = re.compile(
    r"\b(?:costs?|expenses?|income|profit|loss(?:es)?|margin|percent|growth|units?|volumes?|deferred|unearned|"
    r"unbilled|backlog|obligations?|receivables?|inter-?segment|inter-?company|eliminations?|marketing|proceeds)\b|%", re.I)
PART_YEAR = re.compile(
    r"\b(?:quarters?|half|interim|year-to-date|stub|Q[1-4]|"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|[1-9]|1[01])[ -]months?|\d{1,2}[ -]weeks?)\b", re.I)
# Around a table, "sold in the third quarter" dates an event. "Results for the nine months" describes the figures.
PART_YEAR_FIGURES = re.compile(
    r"\b(?:for|during|over|through|covers?|covering|of)\s+(?:the\s+)?(?:\w+\s+)?(?:(?:two|three|four|five|six|seven|eight|nine|ten|eleven|\d{1,2})[ -](?:months?|weeks?)|quarters?|half)\b|"
    r"\b(?:months|quarters?) (?:ended|before|through|up to)\b|\byear-to-date\b|\binterim (?:periods?|results?)\b", re.I)
FULL_YEAR = re.compile(r"\b5[23][ -]weeks?\b", re.I)
SEVERAL_YEARS = re.compile(
    r"\b(?:cumulative(?:ly)?|in aggregate|in the aggregate|combined|(?:two|three|four|five)[- ](?:fiscal[- ])?years?(?: period)?|"
    r"(?:over|across|during) the (?:past|last|prior )?\s?(?:two|three|four|five)|from (?:fiscal )?20\d\d (?:to|through)|since 20\d\d)\b", re.I)
HYPOTHETICAL = re.compile(r"\b(?:pro forma|would|could|expect(?:s|ed)?|forecasts?|projected|budget(?:ed)?|guidance|target(?:ed)?|anticipate[sd]?)\b", re.I)
GONE = r"(?:sold|divested|disposed of|discontinued|separated|spun off|recast|reclassified|restated|re-?presented)"
NOT_RECAST = re.compile(
    rf"\b(?:not|never) (?:been )?{GONE}\b|\b(?:did|do|does|has|have|had|was|were) not (?:\w+ )?(?:sell|divest|dispose|discontinue|separate|spin|recast|reclassify|restate)|"
    rf"\bremains? (?:with)?in continuing\b|\bno (?:\w+ ){{0,3}}(?:divestitures?|disposals?|dispositions?)\b|\bno (?:\w+ ){{0,3}}(?:was|were|has been|have been) {GONE}\b", re.I)
ADDED = re.compile(r"\b(?:acquired|acquisitions?|acquiring|purchased|bought)\b", re.I)
REMOVED = re.compile(r"\b(?:discontinued|divest\w*|dispos\w+|sold|sale of|sell|spin-?off|spun|separat\w+|held[- ]for[- ]sale)\b", re.I)
RETURNED = re.compile(r"\bno longer (?:met|meets?|classified|held)\b|\bdecided to keep\b|\bincluded in continuing\b", re.I)
UP, DOWN = r"increas\w+|rais\w+|added", r"decreas\w+|reduc\w+|lower\w*|cut"
MOVED = re.compile(rf"\b(?:(?P<up>{UP})|(?P<down>{DOWN}))\b[^.$]*\bby (?:approximately |about |roughly |nearly )?$", re.I)
GAP_TO_LAST_YEAR = re.compile(r"\s*(?:below|above|lower|higher|less|more|under|over|ahead|behind)\b", re.I)
SOMEONE_ELSE = re.compile(r"\b(?:buyer|purchaser|acquirer|acquiror)\b|\bto (?-i:[A-Z][\w.&'-]*(?: [A-Z][\w.&'-]*)*), (?:an?|the|which|whose|with)\b", re.I)

# What a passage can say about its own numbers that rules them out.
PASSAGE = (
    ("not_recast", NOT_RECAST),
    ("still_consolidated", re.compile(r"\bcontinue[sd]? to (?:control|consolidate)\b|\b(?:retain|keep|own)\w* (?:\w+ ){0,3}(?:controlling|majority) (?:interest|stake)\b", re.I)),
    ("already_out", re.compile(r"\balready (?:been )?(?:reported|classified|presented|reflected|excluded|removed)\b", re.I)),
    ("not_consolidated", re.compile(r"\bequity method\b|\bunconsolidated\b|\bnot (?:included in our )?consolidated\b", re.I)),
    ("other_currency", re.compile(r"\bin (?:Canadian|Australian|Hong Kong|Singapore|New Zealand) dollars\b|\bin (?:euros?|pounds(?: sterling)?|sterling|yen|Swiss francs|renminbi|yuan|pesos|rupees|won|kron[oae]r?)\b", re.I)),
    ("internal_sales", re.compile(r"\b(?:includ(?:e|es|ed|ing)|gross of|before eliminat\w+)\b[^.]{0,60}\b(?:sales|revenues?) to (?:our|the Company's|its|the) (?:other|continuing|remaining|affiliated)\b|"
                                  r"\bbefore (?:the )?eliminations?\b", re.I)),
)
TABLE_TALK = re.compile(r"\b(?:tables?|below|columns?|follow\w*|shown|amounts|figures|results)\b", re.I)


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


def _half_digit(token: str, unit: str) -> float:
    """How far a printed figure can sit from the true one: half of its last digit, in USD millions."""
    decimals = len(token.strip("$()").partition(".")[2])
    return 0.5 * 10 ** -decimals * UNIT[unit]


def _same(a: float, b: float, slack: float = 0.0) -> bool:
    return math.isclose(a, b, rel_tol=0, abs_tol=max(slack, 1e-9))


def _wrong_direction(change: float, context: str, passage: str = "") -> bool:
    """A sale cannot raise past revenue, and a purchase cannot lower it."""
    if change < 0:
        return bool(ADDED.search(context)) or "contributed" in context.lower() and bool(ADDED.search(passage))
    return bool(REMOVED.search(context)) and not RETURNED.search(context)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=\.)\s+(?=[A-Z(])", text) if s.strip()]


def _sentence(text: str, start: int, stop: int) -> str:
    """Widen the quote to its full sentence, so trimming cannot hide a qualifier."""
    end = text.find(". ", stop)
    return text[text.rfind(". ", 0, start) + 1:end + 1 if end >= 0 else len(text)]


def _nearby(excerpt: str, start: int, stop: int) -> str:
    """The four sentences before the quote, the two after it, and any that mention a table. Real notes run for pages,
    and a remark three paragraphs up is about something else."""
    words = lambda text: _sentences(" ".join(line for line in text.split("\n") if "|" not in line))
    before, after = words(excerpt[:start]), words(excerpt[stop:])
    around = [s for s in before[:-4] if re.search(r"\btables?\b|\bcolumns?\b", s, re.I)] + before[-4:]
    return " ".join([*around, "" if "|" in excerpt[:stop].rsplit("\n", 1)[-1] else excerpt[start:stop], *after[:2]])


def _other_total(text: str, amount: float) -> bool:
    """The passage gives the change in consolidated revenue itself, and it is a different number."""
    for s in _sentences(text):
        if re.search(r"\b(?:consolidated|total|taken together|in all|net effect)\b", s, re.I) and re.search(r"\b(?:sales|revenues?)\b", s, re.I):
            found = re.search(rf"\b(?:declined|decreased|fell|increased|rose|reduced|lower|higher|changed)\b[^.$]*\$ ?({DIGITS}) (billion|million|thousand)", s, re.I)
            if found and not _same(_number(found[1]) * UNIT[found[2].lower()], amount, _half_digit(found[1], found[2].lower())):
                return True
    return False


def _table_row(line: str, offset: int, quote: str, fy: str, amount: float, change: float, before: str, nearby: str) -> tuple[str | None, float]:
    """Require one labelled sales row and the exact cell under the requested year, inside the quote."""
    header = HEAD.fullmatch(line.split("|", 1)[0].strip())
    if not header:
        return "unknown_table_header", 0
    years, unit = YEAR.findall(header[2]), header[1].lower()[:-1]
    if len(set(years)) != len(years) or fy not in years:
        return "period_not_unique", 0
    start = line.rfind("|", 0, offset) + 1
    stop = line.find("|", offset)
    row = line[start:stop if stop >= 0 else len(line)]
    cells = list(re.finditer(r"\S+", row))[-len(years):]
    if len(cells) != len(years) or any(not CELL.fullmatch(c[0]) for c in cells):
        return "invalid_table_layout", 0
    label = re.sub(r"\s\((?:[a-z]|\d)\)\s*$", " ", row[:cells[0].start()], flags=re.I)  # "Net sales (1)" carries a footnote mark
    if re.search(r"[0-9$]|(?:^|\s)[,–—-](?:\s|$)", label):
        return "invalid_table_layout", 0  # an extra cell slid into the label
    if not re.search(rf"\b{SALES}(?: (?:of|from) discontinued operations)?\s*$", label, re.I) or not re.search(SALES, quote, re.I) or NOT_SALES.search(label):
        return "metric_not_revenue", 0
    labels = [re.split(rf"\s(?={CELL.pattern}(?:\s|$))", part.strip(), maxsplit=1)[0].casefold() for part in line.split("|")[1:]]
    if labels.count(label.strip().casefold()) > 1:
        return "ambiguous_row", 0
    about = " ".join(s for s in _sentences(nearby) if TABLE_TALK.search(s))
    if PART_YEAR_FIGURES.search(FULL_YEAR.sub("", about)):
        return "partial_period", 0
    if HYPOTHETICAL.search(about):
        return "hypothetical", 0
    if _wrong_direction(change, label):
        return "direction", 0
    if change < 0 and not REMOVED.search(before + label):
        return "no_removed_business", 0
    cell = cells[years.index(fy)]
    if not offset <= start + cell.start() < start + cell.end() <= offset + len(quote):
        return "amount_not_in_quote", 0
    if not _same(_number(cell[0]) * UNIT[unit], amount, 0.05 if unit == "thousand" else 0):
        return "column_amount_mismatch", 0
    return None, _half_digit(cell[0], unit)


def _attached(text: str) -> list[dict]:
    """Give every dollar amount in a sentence its own metric and its own year."""
    found, last = [], dict(end=0, sales=False, linked=False, year="")
    amounts = list(AMOUNT.finditer(text))
    listed = re.search(r"\brespectively\b", text, re.I) is not None
    for i, m in enumerate(amounts):
        left, right = text[last["end"]:m.start()], text[m.end():amounts[i + 1].start() if i + 1 < len(amounts) else len(text)]
        after, before = re.match(rf"\s*(?:of|in) ({OTHER}|{SALES})\b", right, re.I), list(METRIC.finditer(left))
        if after:
            sales, linked = not re.fullmatch(OTHER, after[1], re.I), True
        elif before:
            sales, linked = before[-1]["sales"] is not None, LINK.fullmatch(left[before[-1].end():]) is not None
        else:  # the next figure in a list, or a comparison: same metric as the one before
            sales, linked = last["sales"], last["linked"] and re.fullmatch(r"[\s\w,()]*", left) is not None
        near = re.match(rf"[^$;]*?\b(?:in|for|during|of|ended|ending)\s+(?:the\s+)?(?:fiscal\s+|full\s+|calendar\s+|years?\s+(?:ended|ending)\s+)*(?:(?:{MONTHS})\s+\d{{1,2}},\s+)?(20\d\d)\b", right, re.I)
        year = near[1] if near else (YEAR.findall(left) or [last["year"]])[-1]
        last = dict(end=m.end(), sales=sales, linked=linked, year=year)
        found.append(last | dict(value=_number(m[1]) * UNIT[m[2].lower()], slack=_half_digit(m[1], m[2].lower()), start=m.start()))
    if listed and len(found) > 1:
        years = YEAR.findall(text[found[-1]["end"]:]) or YEAR.findall(text[:found[0]["start"]])
        for f, year in zip(found, years if len(years) == len(found) else [""] * len(found)):
            f["year"] = year
    return found


def _narrative(line: str, offset: int, quote: str, fy: str, end: str, amount: float, change: float) -> tuple[str | None, float]:
    """Require one amount that is attached to a sales word and to the requested full fiscal year."""
    sentence = _sentence(line, offset, offset + len(quote))
    amounts = _attached(quote)
    if not amounts:
        return "ambiguous_or_missing_amount", 0
    ours = [a for a in amounts if _same(a["value"], amount)]
    if not ours:
        return "amount_not_in_quote", 0
    if not any(a["sales"] and a["linked"] for a in ours):
        return "metric_not_revenue", 0
    fits = [a for a in ours if a["sales"] and a["linked"] and a["year"] == fy]
    if len(fits) != 1 or len({a["value"] for a in amounts if a["sales"] and a["year"] == fy}) != 1:
        return "period_not_unique", 0
    try:
        dates = {datetime.strptime(s, "%B %d, %Y").date().isoformat() for s in DATE.findall(quote)}
    except ValueError:
        return "invalid_date", 0
    if dates and end not in dates and not any(d[4:] == end[4:] for d in dates):
        return "period_end_mismatch", 0
    if PART_YEAR.search(FULL_YEAR.sub("", sentence)):
        return "partial_period", 0
    if re.search(r"\bof which\b", sentence, re.I):
        return "only_part", 0  # the figure is a total, and the sentence goes on to say which part is meant
    if SEVERAL_YEARS.search(sentence):
        return "several_years", 0
    if HYPOTHETICAL.search(sentence):
        return "hypothetical", 0
    if GAP_TO_LAST_YEAR.match(quote[fits[0]["end"]:]):
        return "a_difference", 0
    moved = MOVED.search(quote[:fits[0]["start"]])
    if moved and (change < 0) == bool(moved["up"]):
        return "direction", 0
    if SOMEONE_ELSE.search(quote[:fits[0]["start"]]):
        return "someone_else", 0
    if _wrong_direction(change, sentence, line):
        return "direction", 0
    return None, fits[0]["slack"]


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
    nearby = _nearby(excerpt, pos, pos + len(quote))
    reason = next((name for name, pattern in PASSAGE if pattern.search(nearby)), None)
    if not reason and _other_total(nearby, amount):
        reason = "other_total"
    slack = 0.0
    if not reason:
        reason, slack = (_table_row(line, offset, quote, fy, amount, change, excerpt[:line_start], nearby) if "|" in line
                         else _narrative(line, offset, quote, fy, item["change"]["period_end"], amount, change))
    if reason:
        return result("BLOCKED", reason)
    lights["period"] = "PASS"
    gap = abs(abs(change) - amount)
    if gap > max(slack, 0.0005 * abs(change)):
        return result("BLOCKED", "delta_mismatch")
    if slack > 0.005 * abs(change) or re.search(r"\b(?:approximately|about|roughly|nearly)\b", quote, re.I):
        lights["amount"] = "APPROXIMATE"
        return result("APPROXIMATE")
    lights["amount"] = "PASS"
    return result("PASS_TO_HUMAN")
