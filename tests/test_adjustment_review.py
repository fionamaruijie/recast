from eval.redteam import ROUNDS, replay, tally, as_case, load
from engine.adjustment_review import check

def test_new_adjustments():
    for group in ROUNDS:
        base,new=replay(group,'business'),replay(group,'adjustment')
        assert [b['id'] for a,b in zip(base,new) if b['stopped']!=a['stopped']]==(
            ['C24','C30'] if group=='round4' else [])
    assert tally(replay('round4','adjustment'))==dict(numbers=(32,32),judgment=(2,8),right=(8,20))

def test_no_unrelated_adjustment_or_retroactive_policy():
    data={r['id']:as_case(r) for r in load('round4')}
    item,a=data['C24']
    def revised(old,new):
        return check(item|dict(excerpt=item['excerpt'].replace(old,new)),a)
    assert revised('lowered 2023 net sales by a further','reduced 2023 net sales by a further')['reason']=='additional_adjustment'
    for replacement in ['lowered 2022 net sales','lowered 2023 costs']:
        assert revised('lowered 2023 net sales by a further',replacement+' by a further')['state']=='PASS_TO_HUMAN'
    item,a=data['C30']
    original='applies to periods beginning on or after that date'
    assert revised(original,'has no impact on previously reported years')['reason']=='future_effective_date'
    assert revised(original,'was applied retrospectively')['state']=='PASS_TO_HUMAN'
    assert revised('January 1, 2024','January 1, 2023')['state']=='PASS_TO_HUMAN'
