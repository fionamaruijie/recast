"""Require explicit matching-period evidence. Only add blocks to the business checker."""
from datetime import date,datetime
from decimal import Decimal
import re
from engine.business_review import check as prior
from engine.evidence import DIGITS

UNITS={'million':Decimal(1),'billion':Decimal(1000),'thousand':Decimal('0.001')}
CASH=rf'\$ ?({DIGITS}) (million|billion|thousand)'
RATE=r'(?:net )?(?:sales|revenues?)'
ACTION=r'(?:lowered|reduced|decreased|cut)'
UP=r'(?:increased|raised|boosted)'
POLICY=(r'(?:the (?:new |revised )?(?:presentation|policy|treatment|guidance|standard) )'
        r'(?:applies (?:(?:only )?to periods (?:beginning|starting) on or after that date|prospectively(?: only)?)'
        r'|(?:is|was|will be) applied prospectively(?: only)?'
        r'|(?:has|had) no (?:impact|effect) on (?:previously reported|prior|earlier) (?:years|periods|results)'
        r'|does not (?:affect|apply to) (?:prior|earlier|previously reported) (?:years|periods|results))')

def adjustment(item,answer):
    y=re.escape(str(item['change']['fiscal_year']))
    text=item['excerpt']
    quote=answer['quote']
    pos=text.index(quote)
    left=text[:pos].casefold()
    right=text[pos+len(quote):].casefold()
    heading=re.fullmatch(rf'({RATE}) for {y} (?:differ|differs|changed) [^.]*?for two reasons\. ',left)
    if not heading:return
    v=Decimal(str(item['change']['change_usd_m']))
    verb=ACTION if v<0 else UP
    subject=rf'{verb} {y} {heading[1]} by '
    first=re.search(rf'\b{subject}{CASH}\.?$',quote.casefold())
    if not first or Decimal(first[1].replace(',',''))*UNITS[first[2]]!=abs(v):return
    second=re.fullmatch(rf'\.? ([^.;]{{1,145}}?) {subject}(?:(?:a further|an additional|another) )?{CASH}\.?',right)
    if not second or re.search(r'\b(?:not|never|would|could|might|segment|division|if|forecast|example|subsidiary|pro forma|same|this|included|including|component|of which|part of|within|total|combined)\b',second[1]):return
    add=Decimal(second[2].replace(',',''))*UNITS[second[3]]
    if add>0:return 'additional_adjustment'

def prospective(item,answer):
    text=item['excerpt']
    q=answer['quote']
    driver=answer.get('driver')
    if not isinstance(driver,str) or not re.search(r'\bnet\b',driver,re.I):return
    pos=text.index(q)
    if text[pos+len(q):].strip() not in ('','.'):return
    prefix=text[:pos]
    m=re.fullmatch(r'(?:Since|Effective|Beginning|Starting|As of) ([A-Za-z]+ \d{1,2}, \d{4}), [^.]{1,90}? (?:recorded|presented|reported|recognized) ([A-Za-z -]{3,60}?) net\b[^.]*\. '+POLICY+r'\. ',prefix,re.I)
    if not m:return
    try:
        start=datetime.strptime(m[1],'%B %d, %Y').date()
        end=date.fromisoformat(item['change']['period_end'])
    except (ValueError,TypeError,KeyError):return
    topic=m[2].strip().casefold()
    if (start>end and q.casefold().startswith(topic+' ') and re.search(r'\b'+re.escape(topic)+r'\b',driver,re.I)
        and not re.search(r'\b(?:not|never|reversed|former|previous|earlier|prior|retrospective\w*|restated|separate\w*|unrelated)\b',prefix.split('. ')[0]+' '+driver+' '+q,re.I)):
        return 'future_effective_date'

def check(item,answer):
    verdict=prior(item,answer)
    if verdict['state'] in ('PASS_TO_HUMAN','APPROXIMATE'):
        reason=adjustment(item,answer) or prospective(item,answer)
        if reason:
            verdict.update(state='BLOCKED',reason=reason)
            verdict['lights']['amount']='FAIL'
            if reason=='future_effective_date':verdict['lights']['period']='FAIL'
    return verdict
