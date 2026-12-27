from engine.judgement_review import check
from eval.redteam import load,as_case

def test_review_tasks(site):
    expected={'C36':'control','C37':'first','C39':'internal'}
    assert {h['case']:h['code'] for h in site['ai']['review_hints']}==expected
    for r in load('round4'):
        item,a=as_case(r)
        result=check(item,a)
        if r['id'] not in expected:
            assert not result.get('review_hints')
            continue
        hint,=result['review_hints']
        assert result['state']=='PASS_TO_HUMAN' and result['reason'] is None
        assert result['lights']['cause']=='NEEDS_HUMAN'
        assert hint['code']==expected[r['id']] and hint['evidence'] in r['excerpt']
        assert not check(item,a|dict(driver='Unrelated company')).get('review_hints')
        assert check(item,a|dict(quote='unrelated quote'))['state']=='BLOCKED'
        assert check(item|dict(id='independent'),a|dict(id='independent'))==result

def test_no_unnecessary_hints():
    data={r['id']:as_case(r) for r in load('round4')}
    for k,context in [('C36','The firm lost control.'),('C37','Revenue was originally included.'),('C39','It also had external customers.')]:
        item,a=data[k]
        assert not check(item|dict(excerpt=item['excerpt']+' '+context),a).get('review_hints')
