from eval.redteam import replay, tally, ROUNDS
from engine.amount_review import check

def test_new_amount_stops():
    for group in ROUNDS:
        base,active=replay(group,'period'),replay(group,'amount')
        assert [b['id'] for a,b in zip(base,active) if a['stopped']!=b['stopped']]==(
            ['C17','C18','C25'] if group=='round4' else [])
    assert tally(replay('round4','amount'))==dict(numbers=(27,32),judgment=(2,8),right=(8,20))

def probe(quote,rows,title='Before eliminations',change=-200):
    item=dict(id='probe',excerpt='We sold Steel, now reported in discontinued operations. '+title+
              ':\n(Millions of dollars) 2020 2019 | '+' | '.join(rows),
              change=dict(fiscal_year='2019',period_end='2019-12-31',change_usd_m=change))
    return check(item,dict(id='probe',verdict='SUPPORTED',period_label='2019',quote=quote,amount_usd_m=200,driver='Sale'))

def test_zero_internal_is_conditional():
    q='Total net sales 122 200'
    rows=['Sales to outside customers 120 200','Internal sales 2 0',q]
    out=probe(q,rows)
    assert out['state']=='PASS_TO_HUMAN' and out['lights']['cause']=='NEEDS_HUMAN'
    assert out['review_note']=='zero_internal_sales_at_reported_precision'
    for title in ['First-quarter results before eliminations','Q4 results. Before eliminations','In euros. Before eliminations']:
        assert probe(q,rows,title)['state']=='BLOCKED'
    for bad in ('Internal sales 0 2','Internal sales 2 —','Internal sales 3 0'):
        assert probe(q,[rows[0],bad,q])['state']=='BLOCKED'
    assert probe(q,rows,change=-190)['state']=='BLOCKED'

def test_scope():
    q='Gross sales 230 200'
    assert probe(q,[q,'Returns (2) (3)','Discounts (1) (4)','Net sales 227 193'],'Annual results')['reason']=='gross_instead_of_net'
    assert probe(q,[q,'Costs 25 26'],'Annual results')['state']=='PASS_TO_HUMAN'
    q='Network sales 217 200'
    assert probe(q,[q,'Royalties 15 13'],'Franchisees operate the stores')['reason']=='franchise_scope'
