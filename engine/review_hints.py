"""Advisory checks for the human reviewer. They never decide the disposition."""
from datetime import date, datetime
from decimal import Decimal
import re

NAME = r'[A-Z][\w-]*(?: [A-Z][\w-]*){0,4}'
IPO = re.compile(r'\bour subsidiary ('+NAME+r') completed an initial public offering of (\d{1,3}(?:\.\d{1,4})?)% of its shares[^.]*\. We (?:hold|retain) the other (\d{1,3}(?:\.\d{1,4})?)%')
FIRST = re.compile(r'\bits ('+NAME+r') business in ([A-Z][a-z]+ 20\d\d) and has reported it as a discontinued operation ever since')
SUPPLY = re.compile(r'\b('+NAME+r'), which [^,.]*only for our own [\w -]+ segment,')

def review_hints(item, answer):
    driver=answer.get('driver')
    if not isinstance(driver,str) or item['change']['change_usd_m']>=0:
        return []
    text=item['excerpt']
    quote=answer['quote']
    before=text.partition(quote)[0]
    def mentions(name,source):
        return bool(re.search(r'\b'+re.escape(name)+r'\b',source,re.I))
    notes=[]
    for m in IPO.finditer(before):
        name=m[1]
        if not (mentions(name,driver) and mentions(name,quote)):continue
        if not (50<Decimal(m[3])<100 and Decimal(m[2])+Decimal(m[3])==100):continue
        if re.search(r'\b(?:lost control|deconsolidated|ceased to control|contractual control|voting rights)\b',text,re.I):continue
        notes.append(dict(code='control', title='Control after the IPO', evidence=m[0],
            task=f'Check the consolidation note and voting agreements for {name}. The retained {m[3]}% stake alone cannot establish whether the business left the consolidated accounts.'))
    for m in FIRST.finditer(before):
        if not mentions(m[1],driver):continue
        try:
            end=date.fromisoformat(item['change']['period_end'])
            month=datetime.strptime(m[2],'%B %Y').date()
        except (KeyError,TypeError,ValueError):continue
        if month>=end.replace(day=1) or re.search(r'\b(?:previously|originally) included\b',text,re.I):continue
        notes.append(dict(code='first',title='Original reporting basis', evidence=m[0],
            task=f'Compare the first and latest filings for the year ended {end}. Was {m[1]} already excluded from the original revenue? Check for later corrections before attributing the change.'))
    for m in SUPPLY.finditer(before):
        name=m[1]
        if not mentions(name,driver) or not (mentions(name,quote) or mentions(name.split()[0],quote)):continue
        if re.search(r'\b(?:external customers|external revenue|third.party sales|outside sales|after eliminations|consolidated revenue declined)\b',text,re.I):continue
        notes.append(dict(code='internal',title='Intercompany eliminations',evidence=m[0],
            task=f'Find external sales and intercompany eliminations for {name} in the segment note. Reconcile them to consolidated revenue. Treat missing amounts as unknown.'))
    return notes
