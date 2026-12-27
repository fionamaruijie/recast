"""Read-only review aids. No reviewer decisions are generated here."""
import json
import sqlite3
from engine.config import DATA_DIR
from engine.staircase import filing_url

LINES = {
    'net_income':'NetIncomeLoss',
    'pretax':'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
    'operating_income':'OperatingIncomeLoss', 'gross_profit':'GrossProfit',
    'cost_of_sales':'CostOfGoodsAndServicesSold','cost_of_revenue':'CostOfRevenue',
    'costs_and_expenses':'CostsAndExpenses','noninterest':'NoninterestIncome',
    'net_interest':'InterestIncomeExpenseNet',
}

def annotate(conn, queue):
    notes=json.loads((DATA_DIR/'review_leads.json').read_text())
    cur=conn.cursor()
    cur.row_factory=sqlite3.Row
    refs={(r['eid'],r['end'],r['last_accn']):r for r in cur.execute('select * from review_queue')}
    for row in queue:
        eid=int(row['sec_id'])
        old,new=row['report'],row['latest_report']
        r=refs[eid,row['fiscal_year_end'],new]
        def source(acc):
            cik,=conn.execute("select min(cik) from facts where eid=? and accn=?",(eid,acc)).fetchone()
            return filing_url(cik,acc)
        def values(acc):
            return dict(conn.execute("""select tag,min(val) from facts
                where eid=? and accn=? and start=? and end=?
                group by tag having count(distinct val)=1""",(eid,acc,r['start'],r['end'])))
        a,b=values(old),values(new)
        change=r['last_val']-r['paired_val']
        lead=notes.get(new,{})
        note=link=''
        prompt='Compare scope, units and line items. Find the prior year on the revised basis.'
        if r['discontinued_tag']:
            prompt='Check the disposal schedule and eliminations. A tag alone cannot explain the change.'
        if lead.get('end')==r['end'] and lead.get('delta')==change:
            link=lead['url']
            kind=lead['kind']
            if kind=='LDTI':
                note='Insurance transition on Jan 1, 2021. Attribution of the revenue change remains open.'
                prompt='Trace revenue changes by line. Is a comparable 2020 income statement available?'
            elif kind in ('Note 1','Note 24'):
                note=kind+': prior-period revenue correction matches the delta.'
                prompt='Verify a corrected prior year and reconcile earnings before using any revised pair.'
            else:
                note='California disposals disclosed. Revenue difference not attributed.'
        if r['verdict']=='RELEASE':
            prompt='Within rounding tolerance. No further action under this rule.'
        elif row['historical_display_only']:
            prompt='Historical display only. Check source before any other use.'
        row.update(old_filing_url=source(old),new_filing_url=source(new),
                   denominator_filing_url=source(row['latest_prior_report']),
                   revenue_delta_usd=int(change),prior_delta_usd=int(r['prior_last_val']-r['paired_prior_val']),
                   discontinued_tag=r['discontinued_tag'],direction_flip=r['sign_flip'],
                   feed_reproduces_pair=r['sec_api_match'],evidence_note=note,note_url=link,
                   review_question=prompt)
        for name,tag in LINES.items():
            row[name+'_delta_usd']=int(b[tag]-a[tag]) if tag in a and tag in b else ''
