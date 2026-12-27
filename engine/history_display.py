"""One-decimal historical summaries only. The SQL decision always governs the mixed value."""
import json
import sqlite3
from decimal import Decimal as D, ROUND_HALF_UP
from engine.config import DATA_DIR

def rate(a,b):
    return (D(a)-D(b))*100/D(b)

def rounded(value):
    return value.quantize(D('0.1'),rounding=ROUND_HALF_UP)

def compatible(a,b,u,v):
    return 0<u<v and a%u==b%v==0 and 2*abs(a-b)<u+v

def choose(r, pairs, reports, sources):
    if (r['verdict']!='HOLD' or r['discontinued_tag'] or not r['sec_api_match']
        or abs(r['gap_bps'])>=10 or r['sign_flip'] or r['prior_last_val']<=0
        or abs(r['last_val']-r['paired_val'])>550000):
        return None
    latest=r['last_accn']
    if latest not in sources:return None
    new=reports[latest]
    target=(r['start'],r['end'])
    prev=(r['prior_start'],r['prior_end'])
    if target not in new or prev in new or new[target]['val']!=r['last_val']:return None
    mixed=rate(r['last_val'],r['prior_last_val'])
    eligible=[]
    for p in pairs:
        acc=p['accn']
        if acc not in sources or p['filed']>=r['last_filed'] or p['prior_val']!=r['prior_last_val']:continue
        old=reports[acc]
        shared=old.keys() & new.keys()
        if len(shared)<2 or target not in shared or prev not in old:continue
        if len({old[k]['tag'] for k in shared|{prev}} | {new[k]['tag'] for k in shared})!=1:continue
        u,v=sources[acc]['step'],sources[latest]['step']
        if not all(compatible(old[k]['val'],new[k]['val'],u,v) for k in shared):continue
        if p['prior_val']%u or p['val']!=old[target]['val'] or p['prior_val']!=old[prev]['val']:continue
        value=rate(p['val'],p['prior_val'])
        if value*mixed<=0 or abs(value-mixed)>=D('0.1'):continue
        eligible.append((u,p['filed'],acc,value))
    if not eligible:return None
    _,filed,acc,value=max(eligible,key=lambda x:(-x[0],x[1],x[2]))
    if any(rounded(rate(p['val'],p['prior_val']))!=rounded(value) for p in pairs):return None
    return dict(ticker=r['ticker'],year_end=r['end'],display=f'{rounded(value):.1f}%',
                filed=filed,report=acc,url=sources[acc]['url'],newer_url=sources[latest]['url'],
                changed=rounded(value)!=rounded(mixed))

def correction_source(r,item,options,reports,sources):
    """Permit a changed summary only with a verified note and two matching annual pairs."""
    note=sources[r['last_accn']].get('correction',{})
    if (not note or note.get('year_end')!=r['end'] or note.get('prior_end')!=r['prior_end']
        or note.get('rounding_step')!=sources[r['last_accn']]['step']):return None
    step=note.get('old_step')
    if not step or step!=sources[item['report']]['step']:return None
    old,new=reports[item['report']],reports[r['last_accn']]
    changes=note.get('reclassification',{})
    if set(changes)!={k[1] for k in old.keys() & new.keys()}:return None
    if any(len(v)<2 or sum(v)!=0 for v in changes.values()):return None
    a,b=r['paired_val'],r['paired_prior_val']
    good={p['accn'] for p in options if p['accn'] in note.get('confirmed',[])
          and sources.get(p['accn'],{}).get('step')==step
          and p['filed']<r['last_filed'] and (p['val'],p['prior_val'])==(a,b)
          and all(reports[p['accn']][k]['tag']==old[k]['tag'] for k in
                  [(r['start'],r['end']),(r['prior_start'],r['prior_end'])])}
    if len(good)<2 or item['report'] not in good:return None
    h=D(step)/2
    if b<=h:return None
    bounds=(rate(D(a)-h,D(b)+h),rate(D(a)+h,D(b)-h))
    if any(f'{rounded(v):.1f}%'!=item['display'] for v in bounds):return None
    return sources[sorted(good-{item['report']})[0]]['url']

def candidates(conn,sources=None,*,eid=None):
    if sources is None:
        sources=json.loads((DATA_DIR/'rounding_sources.json').read_text())
    sources={a:s for a,s in sources.items() if s.get('step') in (1000,100000,1000000)
             and s.get('url','').startswith('https://www.sec.gov/Archives/edgar/data/')
             and '/'+a.replace('-','')+'/' in s['url']}
    cur=conn.cursor()
    cur.row_factory=sqlite3.Row
    if not sources:return
    if eid is not None and not any(a in sources for a, in cur.execute(
            "SELECT last_accn FROM review_queue WHERE eid=? AND verdict='HOLD'",(eid,))):
        return
    reports={}
    for v in cur.execute('SELECT * FROM v'):
        reports.setdefault(v['accn'],{})[v['start'],v['end']]=v
    pairs={}
    keys=('eid','start','end','prior_start','prior_end')
    for p in cur.execute('SELECT * FROM same_filing_pair'):
        pairs.setdefault(tuple(p[k] for k in keys),[]).append(p)
    for r in cur.execute("SELECT q.*,i.ticker FROM review_queue q JOIN issuers i USING(eid) ORDER BY i.ticker,q.end"):
        if eid is not None and r['eid']!=eid:continue
        options=pairs.get(tuple(r[k] for k in keys),[])
        item=choose(r,options,reports,sources)
        if item:
            if item['changed']:
                item['confirmation']=correction_source(r,item,options,reports,sources)
                item['mixed_display']=f"{rounded(rate(r['last_val'],r['prior_last_val'])):.1f}%"
            yield item

def summaries(conn,*,eid=None):
    from engine.fee_display import fee_summaries
    result = {(x['ticker'],x['year_end']):x for x in candidates(conn,eid=eid)
            if not x['changed'] or x.get('confirmation')}
    from engine.bank_display import bank_summaries
    for x in bank_summaries(conn,eid):
        result[x["ticker"],x["year_end"]]=x
    for x in fee_summaries(conn,eid):
        result[x['ticker'],x['year_end']]=x
    return result
