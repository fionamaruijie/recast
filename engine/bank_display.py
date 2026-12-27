"""Cross-check manually transcribed five-year schedules. No change to SQL verdicts."""
import json
import sqlite3
from engine.config import DATA_DIR
from engine.history_display import rate, rounded

TAGS = {0: 'InterestIncomeExpenseNet', 1: 'NoninterestIncome', 2: 'Revenues',
        5: 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
        11: 'NetIncomeLoss'}

def reconciles(z):
    if not isinstance(z,list) or len(z)!=12 or any(type(v)!=int for v in z):
        return False
    nii,other,total,cost,loss,pre,tax,cont,disc,gross,nci,net=z
    return (nii+other==total>0 and total-cost-loss==pre and pre-tax==cont
            and cont+disc==gross and gross-nci==net)

def verified_bank_pair(conn,r,ev):
    old,new=r['paired_accn'],r['last_accn']
    if (not ev or r['verdict']!='HOLD' or r['material'] or r['sign_flip']
        or abs(r['gap_bps'])>=100 or not r['sec_api_match']
        or ev.get('paired')!=old or ev.get('end')!=r['end']
        or ev.get('classification')!='processing_fees_to_contra_revenue'
        or ev.get('table')!='Summary of Selected Financial Data' or ev.get('note')!='1'
        or r['prior_last_accn']!=old or r['prior_last_val']!=r['paired_prior_val']):
        return False
    table=ev.get('old_then_new',{})
    year=int(r['end'][:4])
    if set(table)!={f'{y}-12-31' for y in range(year-2,year+2)} or r['prior_end']!=f'{year-1}-12-31':
        return False
    for pair in table.values():
        if not isinstance(pair,list) or len(pair)!=2 or not all(map(reconciles,pair)):
            return False
        a,b=pair
        # Includes discontinued income and noncontrolling interests even if tagged.
        if a[0]!=b[0] or a[4:]!=b[4:] or not (a[1]-b[1]==a[3]-b[3]>0):
            return False
    for idx,(acc,key) in enumerate(((old,'old_url'),(new,'new_url'))):
        if not ev.get(key,'').startswith(f"https://www.sec.gov/Archives/edgar/data/{r['eid']}/{acc.replace('-','')}/"):
            return False
        for y in range(year-1+idx,year+2):
            d=f'{y}-12-31'
            vals=dict(conn.execute("""select tag,min(val) from facts where eid=? and accn=? and start=? and end=?
                       group by tag having count(distinct val)=1""",(r['eid'],acc,f'{y}-01-01',d)))
            if any(vals.get(tag)!=table[d][idx][i]*1000000 for i,tag in TAGS.items()):
                return False
    a,b=table[r['end']]
    c,d=table[r['prior_end']]
    if (a[2]*10**6,b[2]*10**6,c[2]*10**6)!=(r['paired_val'],r['last_val'],r['paired_prior_val']):
        return False
    prior,updated,mixed=rate(a[2],c[2]),rate(b[2],d[2]),rate(b[2],c[2])
    return (prior*mixed>0 and prior*updated>0 and rounded(prior)==rounded(updated)
            and max(prior,updated,mixed)-min(prior,updated,mixed)<1)

def bank_summaries(conn,eid=None):
    evidence=json.loads((DATA_DIR/'bank_sources.json').read_text())
    cur=conn.cursor()
    cur.row_factory=sqlite3.Row
    for r in cur.execute("select q.*,i.ticker from review_queue q join issuers i using(eid) where verdict='HOLD'"):
        if eid is not None and eid!=r['eid']:
            continue
        ev=evidence.get(r['last_accn'])
        if verified_bank_pair(conn,r,ev):
            x,y=[ev['old_then_new'][d][1][2] for d in (r['end'],r['prior_end'])]
            yield dict(ticker=r['ticker'],year_end=r['end'],display=f'{rounded(rate(x,y)):.1f}%',
                       filed=r['last_filed'],report=r['last_accn'],url=ev['new_url'],
                       bank_source=ev['old_url'],amounts=f'{x:,} / {y:,}',changed=False)
