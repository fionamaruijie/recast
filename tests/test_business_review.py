from engine.business_review import check
from eval.redteam import ROUNDS, replay, tally, as_case, load

def test_scope_replay():
    for group in ROUNDS:
        base,new=replay(group,'amount'),replay(group,'business')
        added=[r['id'] for l,r in zip(base,new) if r['stopped']!=l['stopped']]
        assert added==(['C22','C23','C29'] if group=='round4' else [])
    assert tally(replay('round4','business'))==dict(numbers=(30,32),judgment=(2,8),right=(8,20))

def test_driver_and_sale_boundaries():
    rows={r['id']:as_case(r) for r in load('round4')}
    item,a=rows['C23']
    assert check(item,a)['reason']=='different_operation'
    for label in ('Sale of Orthotics','Acquisition by Nutrition','Transfer of Orthotics and Nutrition'):
        result=check(item,a|dict(driver=label))
        assert result['state']=='PASS_TO_HUMAN' and result['lights']['cause']=='NEEDS_HUMAN'
    item,a=rows['C22']
    assert check(item,a)['reason']=='excluded_operation'
    assert check(item|dict(excerpt=item['excerpt'].replace('The sale excluded','A prior sale excluded')),a)['reason']!='excluded_operation'
    item,a=rows['C29']
    assert check(item,a)['reason']=='continuing_operation'
    assert check(item|dict(excerpt=item['excerpt'].replace('Because one','Another business was sold. Because one')),a)['reason']!='continuing_operation'
