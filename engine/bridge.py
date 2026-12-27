"""Opt-in quarterly replay. Evidence is manually transcribed, never inferred from residuals."""
import csv, json, sqlite3
from collections import defaultdict, Counter
from pathlib import Path
from datetime import date
from engine.early_checks import days, proof, evaluate

ROOT = Path(__file__).resolve().parents[1]

def verify(old, new, ev):
    """Amounts in whole USD millions. Return None for unsupported or conflicting bridges."""
    if not ev or ev.get('unit') != 'USDm' or not ev.get('note'):
        return None
    removed = ev.get('disposed')
    if type(removed) != int or not (0 < removed < old and 0 < new < old):
        return None
    method = ev.get('method')
    if method == 'direct':
        adjustment = 0
    elif method == 'eliminations' and ev.get('source'):
        i, j, c, d = [ev.get(k, []) for k in
                     ('inter_before','inter_after','customers_before','customers_after')]
        x = ev.get('exit_index')
        if not (len(i)==len(j)==len(c)==len(d) and type(x)==int and 0<=x<len(i)):
            return None
        if (sum(i)!=ev.get('before') or sum(j)!=ev.get('after') or
            sum(c)!=old or sum(d)!=new or c[x]+i[x]!=removed or j[x] or d[x] or
            any(c[k]+i[k]!=d[k]+j[k] for k in range(len(i)) if k!=x)):
            return None
        adjustment = ev['before'] - ev['after']
    elif method == 'rental' and ev.get('explicit_note') is True and ev.get('support') and ev.get('source'):
        if (len(ev.get('after',[]))!=3 or ev.get('services_before')!=ev.get('services_after')
            or ev.get('services_before') is None or ev.get('before') is None
            or ev['before']+ev['services_before']!=old-removed
            or sum(ev['after'])+ev['services_after']!=new):
            return None
        adjustment = sum(ev['after']) - ev['before']
    else:
        return None
    if (method=='direct' or adjustment>0) and old-removed+adjustment==new:
        return method, adjustment
    return None

def candidates(conn):
    """Frozen three-quarter filter from 十六例研究/replay.py. No outcome labels."""
    q = conn.execute
    data=defaultdict(lambda:defaultdict(set))
    for e,a,f,start,end,t,v in q("select eid,accn,filed,start,end,tag,val from facts where form in ('10-Q','10-Q/A') and days<300"):
     data[e,a,f,start,end][t].add(v)
    by=defaultdict(list);first=defaultdict(list)
    for k,d in data.items():
     e,a,f,start,end=k
     by[e,a].append(k)
     if 1<=days(end,f)<=120:first[e,start,end].append(k)
    annuals=defaultdict(list)
    for e,a,f,fy,t,st,rule in q('select eid,accn,filed,fy_end,tag,status,rule from anchors order by filed desc,accn desc'):
     annuals[e].append((a,f,fy,t,st,rule))
    vs=defaultdict(list)
    for e,a,f,start,end,val in q('select eid,accn,filed,start,end,val from v order by end'):
     vs[e,a].append((start,end,val))
    def screen(e,a,f,end):
     # Require consecutive reports covering overlapping annual periods, with unchanged comparative revenue.
     ars=[r for r in annuals[e] if r[1]<f]
     if len(ars)<2:return '缺相邻年报',[]
     (last,lf,fy,t,st,rule),(prev,pf,py,pt,pst,prule)=ars[:2]
     if st!='VERIFIED' or pst!='VERIFIED' or 'FACE' in (rule,prule) or not (260<=days(fy,end)-1<=285 and 350<=days(py,fy)-1<=380):return '年报未验证或不连续',[]
     recent,earlier=vs[e,last],vs[e,prev]
     if len(recent)!=3 or len(earlier)!=3 or recent[1][:2]!=earlier[-1][:2] or recent[2][1]!=fy or earlier[-1][1]!=py:return '年报期间无法对齐',[]
     if recent[1][2]!=earlier[-1][2]:return '上次年报已改比较数',[]
     # Identify prior-year comparative quarters, and independently check YTD totals.
     comps={}
     for (firm,acc,dt,u,v) in periods[e]:
      if not lf<dt<=f or not recent[2][0]<=u<=v<=fy:continue
      if not 350<=days(v,dt)<=485:continue
      if not any(350<=days(v,k[4])-1<=380 and abs(days(k[3],k[4])-days(u,v))<=7 and t in data[k] for k in by[e,acc]):continue
      if t not in data[e,acc,dt,u,v]:continue
      comps.setdefault((u,v),[]).append((firm,acc,dt,u,v))
     chosen={}
     for (u,v),versions in comps.items():
      orig=[k for k in first[e,u,v] if k[2]<lf and t in data[k]]
      if len(orig)!=1 or len(versions)!=1:continue
      left,right=orig[0],versions[0]
      if len(data[left][t])!=1 or len(data[right][t])!=1:continue
      x,y=[next(iter(data[k][t])) for k in (left,right)]
      if min(x,y)<=0:continue
      # Reject independently verified alternative totals contradicting the tag.
      if any((p:=proof(data[k])) and p.val!=val for k,val in [(left,x),(right,y)]):continue
      chosen[u,v]=(x,y,left[1],right[1])
     pieces=sorted(pair for pair in chosen if 80<=days(*pair)<=100)
     if len(pieces)!=3 or pieces[0][0]!=recent[2][0] or any(days(i[1],j[0])!=2 for i,j in zip(pieces,pieces[1:])):return '单季缺失或无法验证',[]
     arr=[chosen[k] for k in pieces]
     for n in (2,3):
      ytd=chosen.get((pieces[0][0],pieces[n-1][1]))
      if not ytd or ytd[3]!=arr[n-1][3] or ytd[2]!=arr[n-1][2] or (n==3 and ytd[3]!=a):return '缺同版累计数',[]
      if any(abs(sum(x[k] for x in arr[:n])-ytd[k])>max(2e6,ytd[k]*0.0005) for k in (0,1)):return '季度与累计数冲突',[]
     cuts=[(x-y)*100/x for x,y,_,_ in arr]
     return '可复核',[recent[1][1],last,prev,*cuts,ytd[0]/1e6,ytd[1]/1e6,' / '.join(x[2] for x in arr),' / '.join(x[3] for x in arr),pieces[0][0],pieces[-1][1]]
    periods=defaultdict(list)
    for k in data:periods[k[0]].append(k)
    records=[]
    for e,ticker,a,f,end in q('select eid,ticker,accn,filed,end from quarter_check join issuers using(eid) where broken=0 order by filed,ticker'):
     why,row=screen(e,a,f,end)
     records.append((e,ticker,a,f,end,why,row))
    return records

def screen(conn, evidence):
    for e,t,a,f,end,reason,row in candidates(conn):
        rec = dict(ticker=t, eid=e, accession=a, filed=f, period=end, decision=reason,
                   target='',old='',new='',removed='',adjustment='',method='')
        if row:
            rec.update(target=row[0],old=row[6],new=row[7],decision='未达到15%')
            if min(row[3:6])>=15:
                rec['decision']='待核验'
                matches=[v for v in evidence if v.get('new')==a and
                    v.get('old')==row[8].split(' / ')[-1] and
                    (v.get('start'),v.get('end'))==tuple(row[-2:]) and
                    v.get('as_of')==f]
                if len(matches)==1:
                    ev=matches[0]
                    checked=verify(row[6], row[7],ev)
                    if checked:
                        rec.update(method=checked[0], adjustment=checked[1],
                                   removed=ev['disposed'],decision='通过')
        yield rec

def run(conn):
    evidence=json.loads((ROOT/'data/bridge_evidence.json').read_text())
    records=list(screen(conn,evidence))
    base=evaluate(conn)
    targets=set(conn.execute('SELECT eid,last_accn,"end" FROM exceptions WHERE material'))
    known=set()
    all_rows={(r['eid'],r['period']):r for r in base['rows']}
    for r in base['rows']:
        if r['signal']:
            known.update(k for k in targets if k[0]==r['eid'] and k[1] in r['reports'].split(' / '))
    assert len(known)==base['caught']
    annuals=defaultdict(list)
    for e,a,f,end,status in conn.execute('select eid,accn,filed,fy_end,status from anchors'):
        annuals[e].append((a,f,end,status))
    seen=set()
    for r in records:
        ident=r['eid'],r['period']
        assert ident not in seen and not all_rows[ident]['signal']
        seen.add(ident)
        r.update(outcome='',lead='',report='')
        if not r['method']:
            continue
        follow=[x for x in annuals[r['eid']] if x[1]>r['filed'] and 60<=days(r['period'],x[2])-1<=120]
        if len(follow)!=1 or follow[0][3]!='VERIFIED':
            r['outcome']='unknown'
            continue
        a,f,_,_=follow[0]
        key=r['eid'],a,r['target']
        r.update(report=a,lead=days(r['filed'],f)-1,
                 outcome='duplicate' if key in known else 'hit' if key in targets else 'other')
        if r['outcome']=='hit':
            known.add(key)
    print('baseline',base['counts'],base['caught'],base['total'],'rows',len(base['rows']))
    print('evaluated',len(records),Counter(r['decision'] for r in records))
    print('additional',Counter((r['method'],r['outcome']) for r in records if r['method']))
    print('combined',len(known),len(targets),'remaining',len(targets-known))
    for r in records:
        if r['method']:print(r)
    return records

if __name__=='__main__':
    with sqlite3.connect((ROOT/'facts.db').as_uri()+'?mode=ro',uri=True) as db:
        records=run(db)
    with (ROOT/'private/bridge_replay.csv').open('w',encoding='utf-8-sig',newline='') as out:
        w=csv.DictWriter(out,fieldnames=list(records[0]))
        w.writeheader()
        w.writerows(records)
