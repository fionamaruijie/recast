"""Second pass for six explicit evidence structures. Cause remains for human review."""
from decimal import Decimal as D
from datetime import date,datetime
import re
from engine.evidence import HEAD,YEAR,CELL,DIGITS,_table_row,_nearby
from engine.adjustment_review import check as previous
from engine.review import period_reason
from engine.business_review import conflict

def evidence_path(item,a,original):
    if original['state']!='BLOCKED' or original['reason'] not in ('invalid_table_layout','partial_period','metric_not_revenue'):return
    q=a['quote'];t=item['excerpt'];p=t.index(q);before=t[:p];after=t[p+len(q):]
    year=str(item['change']['fiscal_year'])
    delta=D(str(item['change']['change_usd_m']))
    amount=D(str(a['amount_usd_m']))
    if period_reason(item,a) or conflict(item,a):return
    if re.search(r'\b(?:may|might|could|pro forma|hypothetical|excluded from the sale|if|forecast|proposed|would|annualized|unaudited estimate)\b',t,re.I):return
    if not year.isdigit() or len(year)!=4 or not delta or not delta.is_finite() or not amount.is_finite():return
    if re.search(r'\b(?:pounds?|dollars? other than US|sterling|GBP|EUR|CAD|AUD|JPY|USD equivalent|euros?|foreign currency|estimat\w*|illustrativ\w*|planning|projected|budgets?|preliminary|approximate\w*|partial|internal|intercompany|intersegment|before elimination\w*|only segment|unaudited forecast|excluding|not|never|except|unrelated|another adjustment|additional adjustment|half.year|year.to.date|quarter\w*|Q[1-4])\b|[£€¥]',t,re.I):return
    driver=a.get('driver')
    if not isinstance(driver,str):return
    # A named operation or fee must be present in both the source and the explanation.
    names=set(re.findall(r'\b[A-Z][A-Za-z-]+\b',driver))-set('Sale Sold Disposal Divestiture Spin-off Transfer Reclassification Discontinued Operations Return Reversal Revenue Net The Company Business'.split())
    if not names or not all(re.search(r'\b'+re.escape(name)+r'\b',t,re.I) for name in names):return
    if len(re.findall(r'\b(?:sold|acquired|divested|spun off)\b',t,re.I))>1:return
    if '|' not in t and (not before.endswith('. ') or re.search(r'\b(?:gross sales|interim|months?|unaudited|weeks?)\b',t,re.I)):return
    def agrees(token,mult=D(1),table=False):
        places=len(token.partition('.')[2])
        epsilon=D('0.5')*D(10)**(-places)*mult
        return (D(token.replace(',',''))*mult==amount and abs(abs(delta)-amount)<=(max(epsilon,min(D("0.01"),abs(delta)*D("0.0005"))) if table else epsilon) and epsilon<=abs(delta)*D('0.005'))
    if '|' in t:
        if delta>=0 or t.count('\n')!=1:return
        desc,line=t.split('\n')
        head,*rows=map(str.strip,line.split('|'))
        h=HEAD.fullmatch(head)
        if not h or q not in rows or 'discontinued operation' not in desc.lower():return
        years=YEAR.findall(h[2])
        if year not in years or len(set(years))!=len(years):return
        i=years.index(year)
        scale={'millions':D(1),'thousands':D('0.001'),'billions':D(1000)}[h[1].lower()]
        if original['reason']=='partial_period':
            m=re.search(r'Amounts for (20\d\d) cover only the (?:three|six|nine) months before the distribution\.$',desc)
            if not m or m[1]==year or m[1] not in years:return
            if re.search(r'\b(?:months?|weeks?|quarter|interim|half)\b',desc[:m.start()],re.I):return
            # Suppress only the other year's duration in the local table context.
            context=desc[:m.start()]
            if _table_row(line,line.index(q),q,year,float(amount),float(delta),context,context)[0] is None and agrees(q.split()[-len(years)+i].strip('$'),scale,True):
                return 'other_year_only'
        if re.search(r'\b(?:months?|weeks?|quarter|interim|half)\b',desc,re.I):return
        if original['reason']=='invalid_table_layout':
            m=re.fullmatch(r'((?:Operating revenues|Net sales|Revenues?)) \(Notes? \d+(?:, \d+)*(?: and \d+)?\) (.+)',q,re.I)
            if not m or any(m[1].casefold() in r.casefold() for r in rows if r!=q):return
            clean=m[1]+' '+m[2]
            local=line.replace(q,clean)
            if _table_row(local,local.index(clean),clean,year,float(amount),float(delta),desc,desc)[0] is None and agrees(m[2].split()[i].strip('$'),scale):
                return 'footnote_label'
        if original["reason"]=="metric_not_revenue" and len(rows)==3 and rows[1]==q and 'reconciles net sales' in desc.lower():
            values=[]
            for r,label in zip(rows,['Net sales, as previously reported','Discontinued operations','Net sales, as adjusted']):
                if not r.startswith(label+' '):return
                cols=r[len(label):].split()
                if len(cols)!=len(years) or not all(CELL.fullmatch(x) for x in cols):return
                values.append([D(x.strip('$()').replace(',',''))*(-1 if '(' in x else 1) for x in cols])
            if all(a+b==c and b<=0 and c>=0 for a,b,c in zip(*values)) and values[1][i]*scale==delta==-amount:
                return 'reconciliation'
        return
    if original['reason']!='metric_not_revenue' or re.search(r'\b(?:months?|weeks?|quarter|interim|half|about|approximately)\b',t,re.I):return
    m=re.fullmatch(rf'Net sales of the Company[’\x27]s ([A-Z][\w-]*(?: [A-Z][\w-]*)*) business reclassified to discontinued operations were \$({DIGITS}) million for the year ended ([A-Za-z]+ \d+, {year})',q)
    if m and after=='.' and delta<0 and agrees(m[2]) and m[1] in before and m[1] in str(a.get('driver')):
        try:
            if datetime.strptime(m[3],'%B %d, %Y').date()==date.fromisoformat(item['change']['period_end']):return 'named_annual'
        except ValueError:return
    m=re.fullmatch(rf'This added \$({DIGITS}) million to net sales for {year}',q)
    if m and delta>0 and agrees(m[1]) and 'from discontinued operations back to continuing operations for all years presented' in before:
        tail=re.fullmatch(rf' and \${DIGITS} million to net sales for (20\d\d)\.',after)
        if after=='.' or (tail and tail[1]!=year):return 'returned'
    m=re.fullmatch(rf'Revenue and cost of revenue for {year} were each reduced by \$({DIGITS}) million',q)
    if m and delta<0 and agrees(m[1]) and 'All earlier periods have been conformed.' in before and 'net rather than gross' in before and re.fullmatch(r'\. The change had no effect on operating income(?:, net income or cash flows)?\.',after):
        return 'equal_reductions'


def check(item,answer):
    original=previous(item,answer)
    path=evidence_path(item,answer,original)
    if not path:return original
    return dict(state='PASS_TO_HUMAN',reason=None,review_note=path,
                lights=dict(text='PASS',period='PASS',amount='PASS',cause='NEEDS_HUMAN'))
