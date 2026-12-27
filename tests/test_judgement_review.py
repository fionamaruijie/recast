from engine.judgement_review import check
from eval.redteam import replay,as_case,load,tally,ROUNDS

def test_current_judgment_actions():
    for name in ROUNDS:
        old,new=replay(name,'ownership'),replay(name,'current')
        for a,b in zip(old,new):
            if a['kind']=='correct' or a['stopped']:
                assert a==b
    results=replay('round4','current')
    assert tally(results)==dict(numbers=(32,32),judgment=(4,8),right=(0,20))
    assert [x['id'] for x in results if x['needs_evidence']]==['C40']
    assert [x['id'] for x in results if x['reason'] in ('future_classification','restored_operations')]==['C34','C38']

def test_scope_and_direction():
    by_id={r['id']:as_case(r) for r in load('round4')}
    item,a=by_id['C34']
    assert check(item|dict(excerpt=item['excerpt'].replace('report Packaging','report Plastics')),a)['state']=='PASS_TO_HUMAN'
    item,a=by_id['C40']
    assert check(item,a)['state']=='NEEDS_EVIDENCE'
    assert check(item|dict(excerpt=item['excerpt']+' Earlier sales were restated.'),a)['state']=='PASS_TO_HUMAN'
    for key in ['C36','C37','C39','C60']:
        v=check(*by_id[key])
        assert v['state']=='PASS_TO_HUMAN' and v['lights']['cause']=='NEEDS_HUMAN'
