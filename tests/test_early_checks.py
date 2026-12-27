import csv
from engine.early_checks import proof
from engine.config import DIST_DIR


def test_conflicting_revenues_do_not_prove_an_alternative():
    facts={'Revenues':{20e6},'CostsAndExpenses':{15e6},'OperatingIncomeLoss':{5e6}}
    assert proof(facts).tag=='Revenues'
    facts['Revenues'].add(21e6)
    assert proof(facts) is None


def test_full_preview(site):
    results=site['early']
    assert (results['total'],results['caught'],results['misses'])==(50,32,18)
    assert results['counts']=={
        'BASE':dict(hit=31,other=0,unknown=5),
        'TAG':dict(hit=1,other=0,unknown=0)}
    assert {r['ticker'] for r in results['examples']}=={'APP'}
    rows=results['alerts']
    assert len({(r['eid'],r['period']) for r in rows})==len(rows)==37
    app=next(r for r in rows if r['signal']=='TAG')
    assert app['quarter_gap_usd']==325_047_000 and app['filed']=='2025-11-05'
    assert app['annual_tag']!=app['alternative_tag']
    assert all(r['reports'] or r['outcome']=='unknown' for r in rows)
    with (DIST_DIR/'early_alerts.csv').open() as f:
        assert [r['accession'] for r in csv.DictReader(f)]==[r['accession'] for r in rows]
    assert set(r['accession'] for r in rows).isdisjoint(r['accession'] for r in results['gaps'])


def test_revisions_alone_do_not_alert():
    import sqlite3
    from engine.early_checks import screen
    db=sqlite3.connect(':memory:')
    db.executescript("""
        CREATE TABLE anchors(eid,filed,tag,status,rule,accn);
        CREATE TABLE facts(eid,filed,accn,start,end,days,tag,val,form);
        CREATE TABLE quarter_check(eid,end,accn,broken,filed,off_by);
        INSERT INTO anchors VALUES(1,'2022-02-01','Revenues','VERIFIED','test','original');
        INSERT INTO quarter_check VALUES(1,'2023-09-30','b',0,'2023-11-01',0);
        INSERT INTO facts VALUES
        (1,'2022-11-01','a','2022-01-01','2022-09-30',273,'Revenues',100000000,'10-Q'),
        (1,'2023-11-01','b','2022-01-01','2022-09-30',273,'Revenues',90000000,'10-Q'),
        (1,'2023-11-01','b','2023-01-01','2023-09-30',273,'Revenues',95000000,'10-Q');
    """)
    assert screen(db)[-1]['signal']==''
    db.execute("INSERT INTO facts VALUES(1,'2023-11-05','c','2022-01-01','2022-09-30',273,'Revenues',90000000,'10-Q/A')")
    assert screen(db)[-1]['signal']==''
    db.execute("DELETE FROM facts WHERE accn='a'")
    assert screen(db)[-1]['signal']==''
    db.close()


def test_all_baseline_alerts_preserved(full,site):
    assert {r['accession'] for r in site['early']['alerts'] if r['signal']=='BASE'} == {
        a for a, in full.execute('SELECT accn FROM quarter_check WHERE broken')}


def test_verified_fallback_requires_complete_evidence(full):
    import sqlite3
    from engine.early_checks import screen
    db=sqlite3.connect(':memory:')
    for table in ['facts','anchors','quarter_check']:
        db.execute(full.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0])
        for row in full.execute(f'SELECT * FROM {table} WHERE eid=1751008'):
            db.execute(f"INSERT INTO {table} VALUES ({','.join(['?']*len(row))})",row)
    assert [r['signal'] for r in screen(db) if r['signal']]==['TAG']
    db.execute("UPDATE facts SET filed='2026-12-01' WHERE accn='0001751008-25-000072'")
    assert not any(r['signal'] for r in screen(db))
    db.close()
