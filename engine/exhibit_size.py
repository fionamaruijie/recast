"""Count submissions and show planning scenarios without requesting additional pages."""
from engine.exhibit_index import cache,out,universe
import csv
def read(name):
    with (out/name).open() as f:return list(csv.DictReader(f))
def estimate():
    rows=read('8k_index.csv')
    done=read('8k_coverage.csv')
    print('coverage',len(done),'of',len(universe()),'CIKs;',len({r['eid'] for r in done}),'issuers')
    print('submission metadata MiB',round(sum(p.stat().st_size for p in cache.glob('CIK*.json.gz'))/2**20,1))
    assert len({r['acc'] for r in rows})==len(rows)
    print('latest date in index',max((r['filed'] for r in rows),default='n/a'))
    for kind in ['2.01','7.01','8.01','9.01','2.02','']:
        subset=[r for r in rows if kind in r['items']]
        print(kind or 'all filings',len(subset),'issuers',len({r['eid'] for r in subset}))
    for avg in (50,100,250,500):
        print('if compressed KiB per filing',avg,'GiB',round(avg*len(rows)/1024**2,2))
    print('unconfirmed filing windows',sum(r['latest']<'2026-12-01' for r in done))
    print('reference cases found',[r['ticker'] for r in rows if r['acc'] in ('0001558370-21-017039','0001571996-21-000057','0000950103-23-001969')])
if __name__=='__main__':estimate()
