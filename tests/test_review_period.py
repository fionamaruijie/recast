from engine.review import check,period_reason
from eval.redteam import replay,ROUNDS,tally,as_case,load

def test_period_changes_only():
    for name in ROUNDS:
        before=replay(name)
        after=replay(name,'period')
        assert not any(a['stopped'] and not b['stopped'] for a,b in zip(before,after))
        additions=[b['id'] for a,b in zip(before,after) if not a['stopped'] and b['stopped']]
        assert additions==(['C04','C07','C09'] if name=='round4' else [])
    assert tally(replay('round4','period'))==dict(numbers=(24,32),judgment=(2,8),right=(8,20))
    for row in load('round4'):
        result=check(*as_case(row))
        assert result['lights']['cause']=='NEEDS_HUMAN'

def test_no_period_leak():
    def flag(q,pre=''):
        return period_reason(dict(change=dict(period_end='2019-06-30',fiscal_year='2019'),excerpt=pre+q),dict(quote=q))
    assert flag('Sales in calendar 2019')=='calendar_mismatch'
    assert not flag('From 2015 to 2019, sales were the same each year')
    assert not flag('Sales in fiscal 2019','First-quarter results:\n(Millions of dollars) 2020 2019 | Sales 20 30\n')
