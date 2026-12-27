from engine.history_display import summaries, candidates, compatible
from engine.config import DIST_DIR
import csv

def test_full_history_display(full,site):
    items=summaries(full)
    assert {k[0]:v['display'] for k,v in items.items()}==dict(C='4.1%',NDAQ='-0.4%',ADSK='15.8%',CVNA='101.5%',PANW='16.5%',NOW='32.6%',OKTA='42.5%')
    assert len(items)==7 and list(items.values())==site['history']
    assert [(x['ticker'],x['display']) for x in candidates(full) if x['changed']]==[('ADSK','15.8%')]
    with (DIST_DIR/'review_queue.csv').open() as f:
        records=list(csv.DictReader(f))
    shown=[r for r in records if r['historical_display_only']]
    assert len(shown)==7 and len(records)==98
    for row in shown:
        h=items[row['ticker'],row['fiscal_year_end']]
        assert row['decision']=='HOLD' and row['at_least_one_point']=='no'
        assert (h['url'],h['display'])==(row['historical_source'],row['historical_display_only'])
        for page in ('companies.html','method.html'):
            assert h['url'] in (DIST_DIR/page).read_text()
    assert sum(r['at_least_one_point']=='yes' and r['decision']=='HOLD' for r in records)==50

def test_no_verified_sources_no_display(full):
    assert not list(candidates(full,{}))

def test_precision_limits():
    assert not compatible(80550000,80000000,100000,1000000)
    assert compatible(8027500000,8027000000,100000,1000000)
    assert not compatible(3973465000,3974000000,1000,1000000)

def test_changed_display_requires_all_evidence(full):
    import json
    from engine.config import DATA_DIR
    sources=json.loads((DATA_DIR/'rounding_sources.json').read_text())
    note=sources['0000769397-23-000036']['correction']
    def verified():
        return any(x.get('confirmation') for x in candidates(full,sources,eid=769397))
    assert verified()
    note['reclassification']['2021-01-31'][0]+=1
    assert not verified()
    note['reclassification']['2021-01-31'][0]-=1
    note['confirmed'].pop(0)
    assert not verified()
    del sources['0000769397-23-000036']['correction']
    assert not verified()

def test_fee_evidence(full):
    import json,sqlite3
    from engine.config import DATA_DIR
    from engine.fee_display import verified_fee_pair
    cur=full.cursor()
    cur.row_factory=sqlite3.Row
    r=dict(cur.execute("select q.* from review_queue q join issuers using(eid) where ticker='NDAQ'").fetchone())
    ev=json.loads((DATA_DIR/'fee_sources.json').read_text())[r['last_accn']]
    assert verified_fee_pair(full,r,ev)
    for change in [dict(gap_bps=10),dict(sign_flip=1),dict(discontinued_tag=1),dict(last_val=4000000000)]:
        assert not verified_fee_pair(full,r|change,ev)
    for change in [dict(confirmation=''),dict(classification='error'),dict(earlier_pair_usd=[])]:
        assert not verified_fee_pair(full,r,ev|change)
    ev['rebates_and_fees_usd_millions']['2020-12-31'][1][0]+=1
    assert not verified_fee_pair(full,r,ev)

def test_bank_evidence(full):
    import json,sqlite3
    from copy import deepcopy
    from engine.config import DATA_DIR
    from engine.bank_display import verified_bank_pair
    cur=full.cursor()
    cur.row_factory=sqlite3.Row
    r=dict(cur.execute("select * from review_queue where eid=831001 and end='2023-12-31'").fetchone())
    ev=json.loads((DATA_DIR/'bank_sources.json').read_text())[r['last_accn']]
    assert verified_bank_pair(full,r,ev)
    assert list(summaries(full,eid=831001))==[('C','2023-12-31')]
    for change in [dict(material=1),dict(gap_bps=-100),dict(sign_flip=1),dict(last_val=1),dict(sec_api_match=0)]:
        assert not verified_bank_pair(full,r|change,ev)
    for key in ev['old_then_new']:
        for side in range(2):
            for col in range(12):
                bad=deepcopy(ev)
                bad['old_then_new'][key][side][col]+=1
                assert not verified_bank_pair(full,r,bad)
    del ev['old_then_new'][r['prior_end']]
    assert not verified_bank_pair(full,r,ev)
