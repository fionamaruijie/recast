"""Reject explicit contradictions. Never promote a claim to a verified cause."""
import re
from engine.amount_review import check as amount_check

DEAL=re.compile(r'\bThe ([A-Z][\w-]*(?: [A-Z][\w-]*){0,4}) (?:business|product line|division|segment|unit) was (?:sold|spun off|divested)\b')
EVENT=re.compile(r'^(?:sale|spin-off|divestiture|disposal) of (?:the )?(.+)$',re.I)

def conflict(item,answer):
    if item['change']['change_usd_m']>=0:return
    text=item['excerpt']
    quote=answer['quote']
    n=text.index(quote)
    before=re.split(r'(?<=[.!?])\s+',text[:n])[-1]
    after=text[n+len(quote):]
    if (re.fullmatch(r'The (?:sale|transaction|divestiture) (?:specifically )?excluded\s+',before,re.I)
            and re.match(r'the [^,.;]{1,80}, which (?:had|reported|generated)\b',quote,re.I)
            and not re.search(r'\b(?:later|subsequent\w*|separate\w*|instead|another|second|sold|divested|spun off)\b',after,re.I)):
        return 'excluded_operation'
    driver=answer.get('driver')
    event=EVENT.fullmatch(driver.strip()) if isinstance(driver,str) else None
    owner=DEAL.match(before)
    if (event and owner and re.fullmatch(r'[^.;]*;\s*',before[owner.end():])
            and re.match(r'it (?:had|reported|generated)\b',quote,re.I)):
        deals=list(DEAL.finditer(text))
        normalized=event[1].casefold()
        named=[d for d in deals if normalized in {d[1].casefold()+suffix for suffix in
               ('',' business',' division',' segment',' product line',' unit')}]
        if (len(named)==1 and owner[1].casefold()!=named[0][1].casefold()
                and not re.search(r'\b(?:also known as|formerly|renamed|trading as|aka)\b',text,re.I)):
            return 'different_operation'
    if (re.match(r'The (?:plant|unit|division|business|segment) (?:had|reported|generated)\b',quote,re.I)
        and re.match(r'^\.\s+(?:Because one (?:plant|unit|division) [^.,]{1,70}falls short of a strategic shift, )?its results (?:stay|remain) in continuing operations(?: for every year shown)?[.,]',after,re.I)
        and not re.search(r'\b(?:pricing|gross|net of|reclassif\w* fees|correction)\b',str(driver),re.I)):
        return 'continuing_operation'

def check(item,answer):
    verdict=amount_check(item,answer)
    if verdict['state'] in ('PASS_TO_HUMAN','APPROXIMATE'):
        reason=conflict(item,answer)
        if reason:
            verdict.update(state='BLOCKED',reason=reason)
            verdict['lights']['amount']='FAIL'
    return verdict
