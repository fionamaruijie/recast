"""Additional quarterly screens. Generate signals before attaching annual outcomes."""
from collections import defaultdict
from datetime import date
from engine.anchor import decide
from engine.config import CANDIDATES


def days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1


def proof(values):
    if any(len(v) != 1 for v in values.values()):
        return None
    result = decide({tag: next(iter(vals)) for tag, vals in values.items()})
    return result if result.status == "VERIFIED" else None


def screen(conn):
    anchors = defaultdict(list)
    for eid, filed, tag in conn.execute("""SELECT eid,filed,tag FROM anchors
      WHERE status='VERIFIED' AND rule<>'FACE' ORDER BY filed DESC,accn DESC"""):
        anchors[eid].append((filed,tag))
    base = {(eid,end):(accn,broken) for eid,end,accn,broken in
            conn.execute('SELECT eid,"end",accn,broken FROM quarter_check')}
    # Each fact belongs to a specific filing and period. Never pool columns across filings.
    values = defaultdict(lambda: defaultdict(set))
    current = defaultdict(set)
    quarters = defaultdict(list)
    for eid,filed,accn,start,end,n,tag,val in conn.execute("""SELECT eid,filed,accn,start,"end",days,tag,val
      FROM facts WHERE form IN ('10-Q','10-Q/A') AND
      (days BETWEEN 80 AND 100 OR days BETWEEN 260 AND 285)"""):
        key = (eid,filed,accn,start,end)
        values[key][tag].add(val)
        if tag in CANDIDATES and 0 <= days(end,filed)-1 < 120:
            current[eid,end].add(key)
    for key in values:
        if days(key[3], key[4]) <= 100:
            quarters[key[0]].append(key)
    rows = []
    for (eid,end), periods in sorted(current.items()):
        if (eid,end) in base:
            continue
        reports = sorted(k for k in periods if days(k[3],end)>=260)
        if not reports:
            continue
        first = reports[0][1]
        tag = next((t for f,t in anchors[eid] if f<=first),None)
        row = dict(eid=eid,period=end,filed=first,accession=reports[0][2],annual_tag=tag,
                   signal='',comparison='no verified quarter chain',
                   alternative_tag='',quarter_gap_usd=None,quarter_sources='')
        rows.append(row)
        if not tag:
            row['comparison']='no prior verified annual tag'
            continue
        if len([k for k in reports if k[1]==first])!=1:
            continue
        k=reports[0]
        nine=proof(values[k])
        if not nine or tag in values[k] or nine.tag == tag:
            continue
        pieces = defaultdict(list)
        for q in quarters[eid]:
            if q[1]<=first and q[3]>=k[3] and q[4]<=end and nine.tag in values[q]:
                pieces[q[3],q[4]].append(q)
        chain = []
        for items in pieces.values():
            last = max(q[1] for q in items)
            latest = [q for q in items if q[1] == last]
            if len(latest) != 1:
                chain = []
                break
            chain.append(latest[0])
        chain.sort(key=lambda q:q[3])
        if (len(chain)!=3 or chain[0][3]!=k[3] or chain[-1][4]!=end
            or any(days(a[4],b[3])!=2 for a,b in zip(chain,chain[1:]))):
            continue
        proofs = [proof(values[q]) for q in chain]
        if any(not p or p.tag!=nine.tag for p in proofs):
            continue
        gap=sum(p.val for p in proofs)-nine.val
        row.update(alternative_tag=nine.tag,quarter_gap_usd=gap,comparison='verified alternative',
                   quarter_sources=' / '.join(q[2] for q in chain))
        if abs(gap)>max(2_000_000,abs(nine.val)*0.0005):
            row['signal']='TAG'

    # Keep every original quarterly decision, even if the fallback cannot parse that filing.
    for eid,end,filed,accn,gap,broken in conn.execute(
            'SELECT eid,end,filed,accn,off_by,broken FROM quarter_check ORDER BY eid,end'):
        rows.append(dict(eid=eid,period=end,filed=filed,accession=accn,
                         annual_tag=next((t for f,t in anchors[eid] if f<=filed),None),
                         signal='BASE' if broken else '',comparison='original',
                         alternative_tag='',quarter_gap_usd=gap,quarter_sources=''))
    return sorted(rows, key=lambda r:(r['eid'],r['period']))


def evaluate(conn):
    rows=screen(conn)
    reports=defaultdict(list)
    for eid,fy,accn,filed,status in conn.execute('SELECT eid,fy_end,accn,filed,status FROM anchors'):
        reports[eid].append((fy,accn,filed,status))
    targets={(eid,accn,period) for eid,accn,period in conn.execute(
        'SELECT eid,last_accn,"end" FROM exceptions WHERE material')}
    tickers=dict(conn.execute('SELECT eid,ticker FROM issuers'))
    caught=set()
    for r in rows:
        eid=r['eid']
        follow=[a for fy,a,f,status in reports[eid] if 60<=days(r['period'],fy)-1<=120
                and f>r['filed'] and status=='VERIFIED']
        hits={t for t in targets if t[0]==eid and t[1] in follow}
        if r['signal']:
            caught.update(hits)
        r.update(ticker=tickers[eid],outcome='hit' if hits else 'other' if follow else 'unknown',
                 reports=' / '.join(sorted(follow)),affected=' / '.join(sorted(t[2] for t in hits)))
    counts={s:{o:sum(r['signal']==s and r['outcome']==o for r in rows)
               for o in ('hit','other','unknown')} for s in ('BASE','TAG')}
    return dict(rows=rows,counts=counts,total=len(targets),caught=len(caught),
                recovered=sum(bool(r['alternative_tag']) for r in rows))


def preview(conn):
    result = evaluate(conn)
    rows = result.pop('rows')
    alerts = [r for r in rows if r['signal']]
    added = [r for r in alerts if r['signal'] != 'BASE']
    examples=[]
    for r in added:
        if r['outcome'] != 'hit':
            continue
        reason = f"Quarterly sum differs by ${abs(r['quarter_gap_usd'])/1e6:,.3f}m"
        examples.append(dict(ticker=r['ticker'],filed=r['filed'],reason=reason,affected=r['affected']))
    result.update(alerts=alerts,examples=examples,added=len(added),
                  baseline=result['counts']['BASE']['hit'],
                  misses=result['total']-result['caught'],
                  recall=f"{result['caught']/result['total']:.0%}" if result['total'] else 'n/a',
                  gaps=[r for r in rows if r['comparison'] in ('no prior verified annual tag',
                        'no verified quarter chain')])
    return result
