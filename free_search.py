"""Free public feeds. All results are unverified leads, never application authorization."""
import json, re, time, hashlib
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from html import unescape
from discovery import safe_url, company_key, date
import jobsearch
from integrations import current_profile
PROVIDERS=('jobicy','himalayas','remotive','hackernews','remoteok')
INTERVAL={'jobicy':21600,'himalayas':21600,'remotive':86400,'hackernews':21600,'remoteok':21600}

def get(url):
    with urlopen(Request(url,headers={'User-Agent':'PersonalJobSearch/0.12','Accept':'application/json'}),timeout=30) as r:
        raw=r.read(12_000_001)
    if len(raw)>12_000_000: raise ValueError('Feed too large')
    return json.loads(raw)

def clean(x): return unescape(re.sub(r'<[^>]+>',' ',str(x or ''))).strip()
def stamp(x):
    if isinstance(x,(int,float)):
        try: return datetime.fromtimestamp(x,timezone.utc).isoformat()
        except (ValueError,OverflowError,OSError): return ''
    d=date(x); return d.isoformat() if d else ''

def fetch(provider,cfg,getter=get):
    if provider=='jobicy': return getter('https://jobicy.com/api/jobs?count=100&geo=usa')['jobs']
    if provider=='remotive': return getter('https://remotive.com/api/remote-jobs')['jobs']
    if provider=='remoteok':
        data=getter('https://remoteok.com/api')
        return [j for j in data if isinstance(j,dict) and j.get('position')]
    if provider=='himalayas':
        result=[]
        for offset in range(0,20*min(int(cfg['pages']),5),20):
            page=getter('https://himalayas.app/jobs/api?'+urlencode({'limit':20,'offset':offset}))['jobs']; result.extend(page)
            if len(page)<20: break
            time.sleep(1.2)
        return result
    stories=getter('https://hn.algolia.com/api/v1/search_by_date?'+urlencode({'query':'Ask HN: Who is hiring?','tags':'story,author_whoishiring','hitsPerPage':10}))['hits']
    story=next((x for x in stories if x.get('title','').lower().startswith('ask hn: who is hiring?')),None)
    if not story: return []
    tree=getter('https://hn.algolia.com/api/v1/items/'+str(int(story['objectID'])))
    return tree['children']

def normalize(provider,j):
    if provider=='jobicy':
        ident,title,company,loc,url,desc,posted=(j.get(k) for k in ('id','jobTitle','companyName','jobGeo','url','jobDescription','pubDate'))
    elif provider=='himalayas':
        ident,title,company,url,desc,posted=(j.get(k) for k in ('guid','title','companyName','applicationLink','description','pubDate')); loc=', '.join(j.get('locationRestrictions') or []) or 'Remote (restriction unknown)'
    elif provider=='remoteok':
        ident,title,company,loc,url,desc,posted=(j.get(k) for k in ('id','position','company','location','url','description','date')); loc=loc or 'Remote'
    elif provider=='remotive':
        ident,title,company,loc,url,desc,posted=(j.get(k) for k in ('id','title','company_name','candidate_required_location','url','description','publication_date'))
    else:
        ident=j.get('id'); desc=j.get('text') or ''; header=clean(re.split(r'<p>|<br\s*/?>',desc,maxsplit=1,flags=re.I)[0]); parts=[x.strip() for x in header.split('|')];
        if len(parts)<2 or not parts[0] or not parts[1]: return None
        company,title=parts[:2]; loc=' | '.join(parts[2:]); url='https://news.ycombinator.com/item?id='+str(ident); posted=j.get('created_at')
    if not ident or not title or not company or not safe_url(str(url or '')): return None
    return dict(id=str(ident),title=clean(title),company=clean(company),location=clean(loc),url=url,description=clean(desc),posted=stamp(posted))

def setup(c):
    c.execute('CREATE TABLE IF NOT EXISTS free_feed_cache(provider TEXT PRIMARY KEY,fetched REAL NOT NULL,payload TEXT NOT NULL)'); c.commit()

def matches(j,cfg):
    # Match meaningful role words in title, not incidental mentions in long descriptions.
    words=set(re.findall(r'[a-z0-9]+',j['title'].lower())); stop={'junior','entry','level','associate','i','ii','a','the'}
    return any((qwords:=set(re.findall(r'[a-z0-9]+',q.lower()))-stop) and qwords<=words for q in cfg['queries'])

def search(c,cfg,cancel=lambda:False,progress=lambda x:None,loader=None):
    setup(c); p=current_profile(); known={company_key(r[0]) for r in c.execute('SELECT name FROM employers')} | {company_key(r[0]) for r in c.execute('SELECT DISTINCT company FROM jobs')}; new=set(); out=dict(new_listings=0,updated_listings=0,new_employers=0,errors=[],queries_completed=0,providers={})
    providers=[x for x in cfg['providers'] if x in PROVIDERS]
    for i,provider in enumerate(providers):
        if cancel(): break
        progress(dict(task='search',done=i,total=len(providers),phase='Fetching public feed',company=provider))
        stats=dict(fetched=0,matched=0,new=0,updated=0,cached=False); out['providers'][provider]=stats
        try:
            cached=c.execute('SELECT fetched,payload FROM free_feed_cache WHERE provider=?',(provider,)).fetchone()
            if loader is None and cached and time.time()-cached[0]<INTERVAL[provider]: raw=json.loads(cached[1]); stats['cached']=True
            else:
                raw=(loader or fetch)(provider,cfg)
                if not isinstance(raw,list): raise ValueError('Invalid feed response')
                if loader is None:
                    with c: c.execute('INSERT OR REPLACE INTO free_feed_cache VALUES(?,?,?)',(provider,time.time(),json.dumps(raw)))
            stats['fetched']=len(raw); seen=set()
            for item in raw:
                if cancel(): break
                if not isinstance(item,dict): continue
                j=normalize(provider,item)
                if not j or j['id'] in seen or not matches(j,cfg): continue
                seen.add(j['id']); stats['matched']+=1
                score,reason=jobsearch.rank(j['title'],j['location'],j['description'],p); now=jobsearch.now()
                with c:
                    old=c.execute('SELECT id FROM jobs WHERE source=? AND external_id=?',(provider,j['id'])).fetchone()
                    if old:
                        ident=old[0]; c.execute('UPDATE jobs SET title=?,location=?,url=?,description=?,score=?,reason=?,last_seen=? WHERE id=?',(j['title'],j['location'],j['url'],j['description'],score,reason,now,ident))
                    else:
                        ident=c.execute('INSERT INTO jobs(company,source,external_id,title,location,url,description,score,reason,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(j['company'],provider,j['id'],j['title'],j['location'],j['url'],j['description'],score,reason,now,now)).lastrowid
                    c.execute('INSERT INTO search_details VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET posted=excluded.posted,query=excluded.query',(ident,j['posted'],'free feed'))
                stats['updated' if old else 'new']+=1; out['updated_listings' if old else 'new_listings']+=1
                if company_key(j['company']) not in known: new.add(company_key(j['company']))
            if not cancel(): out['queries_completed']+=1
        except Exception as e: out['errors'].append(dict(provider=provider,error=str(e)))
        out['new_employers']=len(new); progress(dict(task='search',done=i+1,total=len(providers),phase='Provider finished',company=provider,**out))
    return out
