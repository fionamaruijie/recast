from eval.redteam import ROUNDS, replay, tally, as_case, load
from engine.second_pass import check

def test_only_correct_cases_move_to_human():
    for group in ROUNDS:
        old,new=replay(group,'adjustment'),replay(group,'second_pass')
        assert [b['id'] for a,b in zip(old,new) if a['stopped']!=b['stopped']]==(
            ['C41','C43','C48','C50','C52','C54'] if group=='round4' else [])
    assert tally(replay('round4','second_pass'))==dict(numbers=(32,32),judgment=(2,8),right=(2,20))

def test_no_weakening_when_context_changes():
    for r in load('round4'):
        if r['id'] not in ('C41','C43','C48','C50','C52','C54'):continue
        item,a=as_case(r)
        v=check(item,a)
        assert v['state']=='PASS_TO_HUMAN' and v['review_note'] and v['lights']['cause']=='NEEDS_HUMAN'
        assert check(item,a|dict(driver='Other Company'))['state']=='BLOCKED'
        for prefix in ['Planning purposes only. ','In British pounds. ','Figures cover six months. ']:
            assert check(item|dict(excerpt=prefix+item['excerpt']),a)['state']=='BLOCKED'
        assert check(item,a|dict(amount_usd_m=3))['state']=='BLOCKED'
        assert check(item|dict(change=item['change']|dict(change_usd_m=-item['change']['change_usd_m'])),a)['state']=='BLOCKED'
