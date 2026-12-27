"""Fetch SEC filing indexes and financial exhibits. No access to outcome labels."""
import re,csv,sys,gzip
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from engine.exhibit_index import fetch,cache,out
def links(html,base):
    for tr in BeautifulSoup(html,'html.parser').select('tr'):
        cells=tr.select('td')
        if len(cells)<4:continue
        kind=cells[3].get_text(strip=True).upper()
        if not re.match(r'EX-(99|13)\b',kind):continue
        a=cells[2].find('a',href=True)
        if not a:continue
        name=urlsplit(a['href'].split('doc=')[-1]).path.split('/')[-1]
        if re.fullmatch(r'[a-zA-Z0-9_.-]+',name):yield kind,name,base+name

def run():
    with (out/'8k_index.csv').open() as fp:
        rows=list(csv.DictReader(fp))
    def priority(r):
        items=r['items']
        return (0 if '2.01' in items else 1 if '7.01' in items else 2 if '8.01' in items else 3,r['filed'])
    with (out/'8k_files.csv').open('w') as fp:
        wr=csv.writer(fp);wr.writerow(['eid','ticker','filed','acc','type','url','status','cache'])
        for n,r in enumerate(sorted(rows,key=priority)):
            a=r['acc']
            assert re.fullmatch(r'\d{10}-\d{2}-\d{6}',a)
            base='https://www.sec.gov/Archives/edgar/data/'+str(int(r['cik']))+'/'+a.replace('-','')+'/'
            prefix=[r['eid'],r['ticker'],r['filed'],a]
            url=base+a+'-index.htm'
            idx=fetch(url,cache/(a+'.index.gz'))
            entries=list(links(idx,base))
            if not entries:
                wr.writerow(prefix+['index',url,'no matched exhibit',a+'.index.gz'])
            for kind,name,url in entries:
                file=cache/(a+'_'+name+'.gz')
                fetch(url,file)
                wr.writerow(prefix+[kind,url,'cached',file.name])
            fp.flush()
            if n%100==0:print(n+1,len(rows),flush=True)
if __name__=='__main__':run()
