"""Two narrow cross-checks for sales already reclassified. No automatic release or causal signoff."""
import re,calendar
from decimal import Decimal as D
from datetime import datetime,date
from engine.evidence import DIGITS
from engine.second_pass import check as baseline

NUMBERS='one two three four five six seven eight nine ten eleven twelve'.split()
WHEN=r'([A-Za-z]+ \d{1,2}, 20\d\d)'
NAME=r"([A-Z][\w-]*(?: [A-Z][\w-]*){0,4})"
def parse_date(token):
    return datetime.strptime(token,'%B %d, %Y').date()

def _path(item,a):
    change=item['change']
    q=a['quote'];t=item['excerpt'];before,after=t.split(q)
    driver=a.get('driver','')
    if not isinstance(driver,str):return
    if not re.search(r'\bdiscontinued operations?\b',driver,re.I):return
    try:end=date.fromisoformat(change['period_end'])
    except (ValueError,TypeError,KeyError):return
    y=str(end.year)
    if y!=str(change['fiscal_year']) or end.day!=calendar.monthrange(end.year,end.month)[1]:return
    amount=D(str(a['amount_usd_m']))
    if -D(str(change['change_usd_m']))!=amount:return
    if not amount.is_finite() or amount<=0:return
    if 'first_usd_m' in change and 'latest_usd_m' in change:
        try:
            if D(str(change['first_usd_m']))-D(str(change['latest_usd_m']))!=amount:return
        except ArithmeticError:return
    def exactly(token):
        return D(token.replace(',',''))==amount
    m=re.fullmatch(rf'Our {y} revenue as (?:first|originally) reported included \$({DIGITS}) million from {NAME} for the ([a-z]+|\d+) months? we owned it, and that amount has been reclassified',q)
    if m and after=='.' and exactly(m[1]):
        name=m[2]
        if not re.fullmatch(re.escape(name)+r' (?:reclassified|moved) to discontinued operations',driver,re.I):return
        acquired=re.fullmatch(r'We acquired '+re.escape(name)+' on '+WHEN+r' and decided in (20\d\d) to sell it, so it is now a discontinued operation\. ',before)
        if not acquired:return
        try:start=parse_date(acquired[1])
        except ValueError:return
        if start.day!=1 or start>end or int(acquired[2])<=end.year:return
        months=(end.year-start.year)*12+end.month-start.month+1
        if 1<=months<=12 and m[3] in (NUMBERS[months-1],str(months)):
            return 'full_ownership_window'
    m=re.fullmatch(rf'For {y}, the business contributed \$({DIGITS}) million, or (?:about|approximately) (\d+(?:\.\d+)?)%, of the net sales we previously reported',q)
    if not m or not exactly(m[1]) or not 0<D(m[2])<=100:return
    if 'first_usd_m' in change:
        try:
            total=D(str(change['first_usd_m']))
            if not total.is_finite() or total<amount:return
            tolerance=D('0.5')*D(10)**(-len(m[2].partition('.')[2]))
            if abs(amount*100/total-D(m[2]))>tolerance:return
        except ArithmeticError:return
    if not re.fullmatch(r'; that amount is now excluded from net sales\.(?: Assets held for sale were:\n[^|\n]*\|[^\n]+)?',after):return
    if '\n' in after:
        header,*rows=after.split('\n')[1].split('|')
        if not re.fullmatch(r'\(Millions of dollars\) 20\d\d 20\d\d ',header):return
        if not all(re.fullmatch(r' (?:Inventories|Property, plant and equipment, net|Total assets held for sale) [\d,.]+ [\d,.]+ *',r) for r in rows):return
    h=re.fullmatch(r'At '+WHEN+r', the Company[’\x27]s '+NAME+r' business met the criteria to be classified as held for sale and as a discontinued operation\. The sale is (?:expected|scheduled) to close in the (first|second|third|fourth) quarter of (20\d\d)\. ',before)
    if not h:return
    try:classified=parse_date(h[1])
    except ValueError:return
    if classified<=end or int(h[4])<=classified.year:return
    if re.fullmatch(re.escape(h[2])+r' business classified as a discontinued operation',driver,re.I):
        return 'percentage_only'

def check(item,answer):
    result=baseline(item,answer)
    if result['state']!='BLOCKED' or result['reason']!='metric_not_revenue':return result
    path=_path(item,answer)
    if not path:return result
    return dict(state='PASS_TO_HUMAN', reason=None, review_note=path,
                lights=dict(text='PASS', period='PASS', amount='PASS', cause='NEEDS_HUMAN'))
