from eval.redteam import ROUNDS, replay, tally, as_case, load
from engine.ownership_review import check

def test_only_two_additions():
    for group in ROUNDS:
        old,new=replay(group,'second_pass'),replay(group,'ownership')
        assert [b['id'] for a,b in zip(old,new) if a['stopped']!=b['stopped']]==(
            ['C57','C60'] if group=='round4' else [])
    assert tally(replay('round4','ownership'))==dict(numbers=(32,32),judgment=(2,8),right=(0,20))

def test_window_and_share():
    data={r['id']:as_case(r) for r in load('round4')}
    for k,bad in [('C57',[('May 1','May 2'),('eight months','nine months')]),
                  ('C60',[('is now excluded','will be excluded'),('contributed $','contributed about $')])]:
        item,a=data[k]
        v=check(item,a)
        assert v['state']=='PASS_TO_HUMAN' and v['lights']['cause']=='NEEDS_HUMAN'
        for x,y in bad:
            assert check(item|dict(excerpt=item['excerpt'].replace(x,y)),a|dict(quote=a['quote'].replace(x,y)))['state']=='BLOCKED'
        assert check(item,a|dict(driver='Other unit moved to discontinued operations'))['state']=='BLOCKED'
    item,a=data['C60']
    def change(first,latest):
        return check(item|dict(change=item['change']|dict(first_usd_m=first,latest_usd_m=latest)),a)['state']
    assert change(2500,2350.4)=='PASS_TO_HUMAN'
    assert change(1000,850.4)=='BLOCKED'
    assert change(2500,2351)=='BLOCKED'
