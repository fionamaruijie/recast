"""Scope contradictions stop a claim. Missing evidence is a separate disposition."""
import re
from engine.ownership_review import check as prior
from engine.review_hints import review_hints

NAME=r'[A-Z][\w-]*(?: [A-Z][\w-]*){0,3}'
FUTURE=re.compile(r'\b(?:we|the company) will (?:begin|start) (?:to report|reporting) ('+NAME+r') as (?:a )?discontinued operations?(?: (?:in|from) (?:the )?(?:(?:first|second|third|fourth) quarter of )?(?:20\d\d|[A-Za-z]+)| next (?:year|quarter))?\.?$',re.I)
RETURN=re.compile(r'(?:^|[.!?]\s+)('+NAME+r') had been (?:shown|reported) as a discontinued operation(?: since [^.;]{1,35})? and is once again part of continuing operations for all (?:years|periods) presented\.\s*$')
def reason(item,answer):
    d=answer.get('driver')
    if not isinstance(d,str) or not d or item['change']['change_usd_m']>=0:return
    q=answer['quote']
    text=item['excerpt']
    pre,post=text.split(q)
    if re.search(r'[“”"]|\b(?:formerly|prior note|earlier filing|subsequent\w*|correction|separate\w*|again sold|amended|alternative|hypothetical|conditional|if|reversal)\b',text+' '+d,re.I):return
    def mentions(s,term):
        return re.search(r'\b'+re.escape(term)+r'\b',s,re.I)
    match=FUTURE.search(post)
    if (match and mentions(q,match[1]) and mentions(d,match[1])
        and re.search(r'\b(?:reported|classified|removed)\b',d,re.I)
        and not re.search(r'\b(?:will|future|expected|planned)\b',d,re.I)
        and not re.search(r'\b(?:already|previously|since|current|annual|quarterly|restated|discontinued)\b',pre+post[:match.start()],re.I)):
        return 'future_classification'
    match=RETURN.search(pre)
    if (match and mentions(d,match[1]) and re.match(r'It had (?:net )?(?:sales|revenues?)\b',q)
        and re.search(r'\bdiscontinued operations?\b',d,re.I) and post.strip() in ('','.')):
        return 'restored_operations'
    if (re.search(r'\b(?:dropped|eliminated|discontinued) [\d,]+ (?:slow-selling )?(?:items|products)\b',pre,re.I)
        and re.match(r'(?:the )?discontinued (?:items|products)\b',q,re.I)
        and re.search(r'\binventory\b',post,re.I)
        and re.search(r'\b(?:items|products)\b',d,re.I)
        and not re.search(r'\b(?:discontinued operations?|recast|restated|reclassified|removed from|deduct\w*|exclud\w*|reduc\w*|adjust\w*|consolidated|revised|divested|spin-off|spun off|reversed)\b',text,re.I)):
        return 'product_evidence'
def check(item,answer):
    result=prior(item,answer)
    if result['state']=='PASS_TO_HUMAN':
        why=reason(item,answer)
        if why:
            result.update(state='NEEDS_EVIDENCE' if why=='product_evidence' else 'BLOCKED',reason=why)
        else:
            hints=review_hints(item,answer)
            if hints:
                result['review_hints']=hints
    return result
