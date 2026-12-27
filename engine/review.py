"""Additional fiscal-period checks after the registered evidence checks."""
import re
from engine.evidence import check as registered_check

INTERIM = re.compile(
    r"(?:(?:first|second|third|fourth)[ -]quarter results|Q[1-4] results|"
    r"(?:(?:three|six|nine) months|quarter) ended(?: [A-Za-z]+ \d{1,2})?)"
    r"(?: of the (?:business|division|segment))?(?: were as follows)?", re.I)
RANGE = re.compile(r"^(?:from\b[^.;|]{0,65}?\b(20\d\d)\s+(?:to|through)\s+(?:the end of )?"
                   r"|between\s+(20\d\d)\s+and\s+)(?:fiscal )?(20\d\d)\b", re.I)

def period_reason(item, answer):
    quote=answer['quote']
    text=item['excerpt']
    end=item['change']['period_end']
    year=str(item['change']['fiscal_year'])
    pos=text.index(quote)
    line=text[:pos].count('\n')
    lines=text.split('\n')
    if '|' in lines[line]:
        if line:
            title=re.split(r'[.!?]\s+',lines[line-1].strip())[-1].rstrip(' :')
            if INTERIM.fullmatch(title):
                return 'interim_table'
        return None
    if not end.endswith('-12-31') and re.search(
            rf'\b(?:in|for|during) (?:the )?(?:(?:calendar(?: year)?|CY) {re.escape(year)}|{re.escape(year)} calendar year)\s*[.]?$',quote,re.I):
        return 'calendar_mismatch'
    m=RANGE.match(quote.strip())
    if m and m[3]==year and int(year)-int(m[1] or m[2])>=2:
        tail=quote.strip()[m.end():]
        if (tail.startswith(',') and not re.search(r'\b(?:annual\w*|each|per year|every|average|alone|20\d\d)\b',tail,re.I)
            and re.search(r'\b(?:generated|brought in|recorded|reported|earned)\b',tail,re.I)):
            return 'cumulative_years'
    return None

def check(item,answer):
    result=registered_check(item,answer)
    if result['state'] in ('PASS_TO_HUMAN','APPROXIMATE'):
        reason=period_reason(item,answer)
        if reason:
            result.update(state='BLOCKED',reason=reason)
            result['lights'].update(period='FAIL',amount='FAIL')
    return result
