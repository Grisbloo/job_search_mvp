"""Personal keyword discovery using the official Adzuna API. Results are leads, not verified vacancies."""
import json,time
from urllib.parse import urlencode
from urllib.request import urlopen
import jobsearch
from discovery import safe_url, company_key
from integrations import current_profile
DEFAULT={'app_id':'','app_key':'','queries':['junior software engineer','software developer','software test engineer','Python developer','simulation engineer'],'location':'','pages':1,'enabled':True,'providers':['jobicy','himalayas','remotive','hackernews','remoteok'],'adzuna_enabled':False}
def config():
    p=jobsearch.ROOT/'private'/'active_search.json'
    return {**DEFAULT,**(json.loads(p.read_text()) if p.exists() else {})}
def configured():
    c=config(); return bool(c['providers'] or (c['adzuna_enabled'] and c['app_id'] and c['app_key']))
def save_config(app_id,app_key,queries,location,pages,enabled,providers=None,adzuna_enabled=False):
    old=config(); queries=list(dict.fromkeys(q.strip() for q in queries if q.strip()))
    if not 1<=len(queries)<=20 or not 1<=int(pages)<=5: raise ValueError('Use 1–20 queries and 1–5 pages')
    p=jobsearch.ROOT/'private'/'active_search.json'; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(dict(app_id=app_id.strip(),app_key=app_key.strip() or old['app_key'],queries=queries,location=location.strip(),pages=int(pages),enabled=bool(enabled),providers=old['providers'] if providers is None else providers,adzuna_enabled=bool(adzuna_enabled))),encoding='utf-8')
def fetch(cfg,query,page):
    params=dict(app_id=cfg['app_id'],app_key=cfg['app_key'],what=query,results_per_page=50,max_days_old=14,full_time=1)
    if cfg['location']: params['where']=cfg['location']
    try:
        with urlopen('https://api.adzuna.com/v1/api/jobs/us/search/'+str(page)+'?'+urlencode(params),timeout=30) as r: return json.load(r)
    except Exception as e: raise RuntimeError('Adzuna request failed: '+type(e).__name__) from None

def setup(c):
    c.execute('CREATE TABLE IF NOT EXISTS search_details(job_id INTEGER PRIMARY KEY, posted TEXT, query TEXT)'); c.commit()
def adzuna_search(c,cancel=lambda:False,progress=lambda x:None,loader=None):
    cfg=config(); setup(c)
    if not (cfg['app_id'] and cfg['app_key']): raise ValueError('Configure Adzuna API credentials in Settings first')
    p=current_profile(); known={company_key(r[0]) for r in c.execute('SELECT name FROM employers')} | {company_key(r[0]) for r in c.execute('SELECT DISTINCT company FROM jobs')}; new_companies=set(); out={'new_listings':0,'updated_listings':0,'new_employers':0,'errors':[],'queries_completed':0}; seen=set()
    for i,q in enumerate(cfg['queries']):
        if cancel(): break
        progress(dict(task='search',done=i,total=len(cfg['queries']),phase='Searching',company=q,**out))
        try:
            for page in range(1,cfg['pages']+1):
                if cancel(): break
                data=(loader or fetch)(cfg,q,page); results=data['results']
                if not isinstance(results,list): raise ValueError('Invalid search response')
                for j in results:
                    jid=str(j.get('id') or ''); title=j.get('title') or ''; company=(j.get('company') or {}).get('display_name') or ''; loc=(j.get('location') or {}).get('display_name') or ''; url=j.get('redirect_url') or ''; desc=j.get('description') or ''
                    if not jid or jid in seen or not title or not company or not safe_url(url): continue
                    seen.add(jid); stamp=jobsearch.now(); score,reason=jobsearch.rank(title,loc,desc,p)
                    with c:
                        old=c.execute("SELECT id FROM jobs WHERE source='adzuna' AND external_id=?",(jid,)).fetchone()
                        if old:
                            ident=old[0]; c.execute('UPDATE jobs SET title=?,location=?,url=?,description=?,score=?,reason=?,last_seen=? WHERE id=?',(title,loc,url,desc,score,reason,stamp,ident))
                        else:
                            ident=c.execute('INSERT INTO jobs(company,source,external_id,title,location,url,description,score,reason,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(company,'adzuna',jid,title,loc,url,desc,score,reason,stamp,stamp)).lastrowid
                        c.execute('INSERT INTO search_details VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET posted=excluded.posted,query=excluded.query',(ident,j.get('created') or '',q))
                    out['updated_listings' if old else 'new_listings']+=1
                    if company_key(company) not in known: new_companies.add(company_key(company))
                if len(results)<50: break
                if loader is None: time.sleep(1)
            if not cancel(): out['queries_completed']+=1
        except Exception as e: out['errors'].append({'query':q,'error':str(e)})
        out['new_employers']=len(new_companies)
        progress(dict(task='search',done=i+1,total=len(cfg['queries']),phase='Query finished',company=q,**out))
    return out


def search(c,cancel=lambda:False,progress=lambda x:None,loader=None):
    # Preserve the old injected Adzuna test interface.
    if loader is not None: return adzuna_search(c,cancel,progress,loader)
    import free_search
    cfg=config(); setup(c)
    result=free_search.search(c,cfg,cancel,progress)
    if cfg['adzuna_enabled'] and cfg['app_id'] and cfg['app_key'] and not cancel():
        paid=adzuna_search(c,cancel,progress)
        for key in ('new_listings','updated_listings','new_employers','queries_completed'): result[key]+=paid[key]
        result['errors']+=paid['errors']
        result['providers']['adzuna']=paid
    return result
