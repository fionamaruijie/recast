"""Evidence for single-report summaries only. Never modify a mixed-rate HOLD."""
import json
from engine.config import DATA_DIR
from engine.history_display import rate,rounded

def verified_fee_pair(conn,r,ev):
    if not ev or ev.get('classification')!='transaction_fees':return False
    old,new=r['paired_accn'],r['last_accn']
    if (r['verdict']!='HOLD' or r['sign_flip'] or r['discontinued_tag'] or not r['sec_api_match']
        or abs(r['gap_bps'])>=10 or r['prior_last_val']!=r['paired_prior_val']
        or ev.get('paired')!=old or ev.get('year_end')!=r['end'] or ev.get('prior_end')!=r['prior_end']
        or ev.get('earlier_pair_usd')!=[r['paired_val'],r['paired_prior_val']]):return False
    prefix=f"https://www.sec.gov/Archives/edgar/data/{r['eid']}/"
    if not all(ev.get(k,'').startswith(prefix+a.replace('-','')+'/') for k,a in
               [('old_url',old),('new_url',new)]):return False
    earlier=ev.get('confirmation','')
    if not earlier.startswith(prefix) or any(a.replace('-','') in earlier for a in (old,new)):return False
    g=rate(r['paired_val'],r['paired_prior_val'])
    mixed=rate(r['last_val'],r['prior_last_val'])
    if g*mixed<=0 or rounded(g)!=rounded(mixed) or abs(g-mixed)*100>=10:return False
    rows=conn.execute("""select a.start,a.end,a.val,b.val,a.tag,b.tag from v a join v b using(eid,start,end)
                        where a.eid=? and a.accn=? and b.accn=?""",(r['eid'],old,new)).fetchall()
    lines=ev.get('rebates_and_fees_usd_millions',{})
    if len(rows)<2 or set(lines)!={k[1] for k in rows} or r['end'] not in lines:return False
    for start,end,a,b,x,y in rows:
        if x!=y or a==b or len(lines[end])!=2:return False
        profits=[]
        for acc,parts,total in zip((old,new),lines[end],(a,b)):
            if len(parts)!=2 or not all(isinstance(n,int) and n>=0 for n in parts):return False
            vals=dict(conn.execute("""select tag,min(val) from facts where eid=? and accn=? and start=? and end=?
                 group by tag having count(distinct val)=1""",(r['eid'],acc,start,end)).fetchall())
            cost=sum(parts)*1000000
            if vals.get('CostOfRevenue')!=cost or vals.get('GrossProfit')!=total-cost:return False
            keys=('GrossProfit','OperatingIncomeLoss','IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest','NetIncomeLoss')
            if any(k not in vals for k in keys):return False
            profits.append(tuple(vals[k] for k in keys))
        if profits[0]!=profits[1]:return False
    return True

def fee_summaries(conn,eid=None):
    import sqlite3
    evidence=json.loads((DATA_DIR/'fee_sources.json').read_text())
    cur=conn.cursor()
    cur.row_factory=sqlite3.Row
    for r in cur.execute("select q.*,i.ticker from review_queue q join issuers i using(eid) where verdict='HOLD'"):
        if eid is not None and r['eid']!=eid:continue
        ev=evidence.get(r['last_accn'])
        if verified_fee_pair(conn,r,ev):
            yield dict(ticker=r['ticker'],year_end=r['end'],display=f"{rounded(rate(r['paired_val'],r['paired_prior_val'])):.1f}%",
                       filed=r['paired_filed'],report=r['paired_accn'],url=ev['old_url'],newer_url=ev['new_url'],
                       fee_source=ev['confirmation'],changed=False)
