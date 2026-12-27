"""SEC submissions inventory. Keep original responses in the ignored cache."""
import csv, gzip, json, os, re, sqlite3, time, sys, shutil
from pathlib import Path
from engine.config import AS_OF, MIN_FILED, CACHE_DIR, DB_PATH, ROOT
from engine.pool import load_lineage
from engine.fetch import RateLimiter, user_agent
import requests
cache=CACHE_DIR/'exhibits'
cache.mkdir(exist_ok=True)
out=ROOT/'private'
limiter=RateLimiter()
session=requests.Session()
def fetch(url,path):
    if path.exists():return gzip.decompress(path.read_bytes())
    if shutil.disk_usage(cache).free<5*1024**3:raise SystemExit('Low disk')
    limiter.wait()
    response=session.get(url,headers={'User-Agent':user_agent()},timeout=35,allow_redirects=False)
    if response.status_code!=200:
        raise SystemExit(f'STOP HTTP {response.status_code} {url}')
    b=response.content
    if not b or b'Undeclared Automated Tool' in b or b'Request Rate Threshold Exceeded' in b:
        raise SystemExit('STOP invalid SEC response')
    if 'data.sec.gov/' in url:json.loads(b)
    tmp=path.with_suffix('.part')
    tmp.write_bytes(gzip.compress(b,compresslevel=2))
    tmp.replace(path)
    return b

def submissions(name):
    if not re.fullmatch(r'CIK\d{10}(-submissions-\d+)?\.json',name):raise ValueError(name)
    return json.loads(fetch('https://data.sec.gov/submissions/'+name,cache/(name+'.gz')))

def universe():
    lineage=load_lineage()[2]
    with sqlite3.connect(DB_PATH.as_uri()+'?mode=ro',uri=True) as db:
        return [(e,t,c) for e,t in db.execute('select eid,ticker from issuers order by eid') for c in lineage.get(e,[e])]

def inventory():
    firms=universe()
    with (out/'8k_universe.csv').open('w') as f:
        w=csv.writer(f); w.writerow(['eid','ticker','cik']); w.writerows(firms)
    print('issuers',len(set(x[0] for x in firms)),'CIKs',len(firms),flush=True)
    if '--list' in sys.argv:return
    with (out/'8k_index.csv').open('w') as f,(out/'8k_coverage.csv').open('w') as c:
        w=csv.writer(f); w.writerow(['eid','ticker','cik','filed','acc','form','items','primary'])
        coverage=csv.writer(c);coverage.writerow(['eid','ticker','cik','latest','count'])
        for i,(eid,t,cik) in enumerate(firms):
            root=submissions(f'CIK{cik:010d}.json')
            assert int(root['cik'])==cik
            blocks=[root['filings']['recent']]
            for x in root['filings']['files']:
                if x['filingTo']>=MIN_FILED and x['filingFrom']<=AS_OF:
                    blocks.append(submissions(x['name']))
            seen=set()
            for b in blocks:
                for n,form in enumerate(b['form']):
                    date=b['filingDate'][n]
                    if form not in ('8-K','8-K/A') or not MIN_FILED<=date<=AS_OF: continue
                    a=b['accessionNumber'][n]
                    if a in seen:continue
                    seen.add(a)
                    w.writerow([eid,t,cik,date,a,form,b['items'][n],b['primaryDocument'][n]])
            coverage.writerow([eid,t,cik,max(blocks[0]['filingDate'],default=''),len(seen)])
            f.flush();c.flush()
            if i%25==0:print(i+1,t,len(seen),flush=True)
if __name__=='__main__':inventory()
