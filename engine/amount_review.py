"""Table scope checks layered on the period checker. No automatic publication."""
import re
from decimal import Decimal
from engine.evidence import CELL, HEAD, YEAR
from engine.review import check as period_check

UNITS={'millions':Decimal(1),'thousands':Decimal('0.001'),'billions':Decimal(1000)}
PRE=re.compile(r'\bbefore (?:the )?eliminations?\s*:\s*$',re.I)
TOTAL=r'total (?:net )?(?:sales|revenues?)'
EXTERNAL=r'(?:sales to|revenues? from) (?:outside|external) customers'
INTERNAL=r'(?:inter[- ]?segment|internal|intercompany) (?:sales|revenues?)'
DEDUCTION=re.compile(r'\b(?:discounts?|returns?|allowances?|rebates?)\b')

def parse(item,answer):
    text,q=item['excerpt'],answer['quote']
    pos=text.index(q)
    start=text.rfind('\n',0,pos)+1
    header,*parts=text[start:].split('\n',1)[0].split('|')
    h=HEAD.fullmatch(header.strip())
    if not h or not parts:return
    years=YEAR.findall(h[2])
    year=str(item['change']['fiscal_year'])
    if year not in years or len(set(years))!=len(years):return
    rows={}
    label=None
    for part in parts:
        fields=part.split()
        cells=fields[-len(years):]
        if len(fields)<=len(years) or not all(CELL.fullmatch(x) for x in cells):return
        key=' '.join(fields[:-len(years)]).casefold()
        if key in rows:return
        rows[key]=tuple(Decimal(x.strip('$()').replace(',',''))*(-1 if '(' in x else 1) for x in cells)
        if q in part:label=key
    if label:
        return text[:start],label,rows,years.index(year),UNITS[h[1].lower()]

def scope(parsed):
    before,label,table,col,_=parsed
    rows={k:v[col] for k,v in table.items()}
    amount=rows[label]
    context=before.strip().split('\n')[-1].casefold()
    if re.fullmatch(r'gross (?:sales|revenues?)',label):
        net=rows.get(label.replace('gross','net'))
        deductions=[v for k,v in rows.items() if DEDUCTION.search(k)]
        if (net is not None and 0<=net<amount and deductions and max(deductions)<=0
                and amount+sum(deductions)==net):
            return 'gross_instead_of_net'
    if re.fullmatch(r'(?:system[- ]?wide|network) (?:sales|revenues?)',label):
        if (re.search(r'\bfranchisees?\b',context)
                and not re.search(r'\b(?:no franchisees|no longer|formerly|all company.owned)\b',context)
                and any(re.search(r'royalt|franchise fees',k) and 0<v<amount for k,v in rows.items())):
            return 'franchise_scope'
    if re.fullmatch(TOTAL,label):
        if not re.search(r'\b(?:before eliminat\w*|prior to elimination)\b',context.split('.')[-1]):return
        outside=[v for k,v in rows.items() if re.fullmatch(EXTERNAL,k)]
        inside=[v for k,v in rows.items() if re.fullmatch(INTERNAL,k) or
                re.fullmatch(r'(?:sales to|revenues? from) (?:\w+ ){1,4}segment',k)]
        if len(outside)==len(inside)==1 and inside[0]>0 and outside[0]+inside[0]==amount:
            return 'pre_elimination'

def zero_internal(item,answer,parsed):
    before,label,rows,col,unit=parsed
    match=PRE.search(before)
    # Never bypass a caption with period, currency or other scope qualifiers.
    if match and not before[:match.start()].rstrip().endswith(('.', '!', '?')):
        return False
    if re.search(r'\b(?:quarter\w*|Q[1-4]|months?|interim|half[- ]year|year[- ]to[- ]date|weeks?)\b',before,re.I):
        return False
    if not match or len(rows)!=3 or not re.fullmatch(TOTAL,label):return False
    outside=[v for k,v in rows.items() if re.fullmatch(EXTERNAL,k)]
    inside=[v for k,v in rows.items() if re.fullmatch(INTERNAL,k)]
    if len(outside)!=1 or len(inside)!=1 or inside[0][col]!=0:return False
    if not all(x+y==t and min(x,y)>=0 for x,y,t in zip(outside[0],inside[0],rows[label])):return False
    change=Decimal(str(item['change']['change_usd_m']))
    if unit*outside[0][col]!=-change or Decimal(str(answer['amount_usd_m']))!=-change:return False
    return True

def check(item,answer):
    result=period_check(item,answer)
    if result['state']=='BLOCKED' and result['reason']=='internal_sales':
        parsed=parse(item,answer)
        if not parsed or not zero_internal(item,answer,parsed):return result
        # Exempt only this heading on a temporary copy. Reapply all other checks.
        before=parsed[0]
        m=PRE.search(before)
        retry=item|{'excerpt':before[:m.start()]+'Figures:\n'+item['excerpt'][len(before):]}
        result=period_check(retry,answer)
        if result['state']!='PASS_TO_HUMAN':
            return result if result['state']=='BLOCKED' else period_check(item,answer)
        result['review_note']='zero_internal_sales_at_reported_precision'
    if result['state'] in ('PASS_TO_HUMAN','APPROXIMATE'):
        parsed=parse(item,answer)
        reason=scope(parsed) if parsed else None
        if reason:
            result.update(state='BLOCKED',reason=reason)
            result['lights']['amount']='FAIL'
    return result
