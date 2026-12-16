"""Workbook ingestion, conservative unified discovery and supported board scans."""
import csv, io, re, time
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from jobsearch import ADAPTERS, rank, now
from integrations import current_profile

def norm(s): return ' '.join(re.findall(r'\w+',str(s or '').casefold()))
def company_key(s): return re.sub(r'\s+(inc|llc|corp|corporation|ltd|limited|co)$','',norm(s))
def date(s):
    if not s: return None
    for fn in (lambda:datetime.fromisoformat(str(s).replace('Z','+00:00')),lambda:parsedate_to_datetime(str(s)),lambda:datetime.strptime(str(s),'%m/%d/%Y')):
        try:
            d=fn(); return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except (ValueError,TypeError,OverflowError): pass
    return None

def setup_discovery(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS imported_history(company TEXT,title TEXT,applied TEXT,status TEXT,url TEXT, UNIQUE(company,title,applied,url)); CREATE TABLE IF NOT EXISTS employer_details(name TEXT PRIMARY KEY,description TEXT); CREATE TABLE IF NOT EXISTS discovery_review(key TEXT PRIMARY KEY, availability TEXT, checked TEXT, status TEXT DEFAULT 'new');''')
    c.commit()

def workbook(data,filename):
    if filename.lower().endswith('.csv'): return {'CSV':list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))}
    from openpyxl import load_workbook
    w=load_workbook(io.BytesIO(data),read_only=False,data_only=False)
    try:
        result={}
        for s in w:
            rows=[]
            for row in s.iter_rows():
                vals=[]
                for cell in row:
                    v=cell.value
                    if getattr(cell,'hyperlink',None): v=cell.hyperlink.target or v
                    if isinstance(v,str) and v.upper().startswith('=HYPERLINK('):
                        m=re.match(r'=HYPERLINK\("([^"]+)"',v,re.I); v=m.group(1) if m else ''
                    vals.append(str(v) if v is not None else '')
                rows.append(vals)
            result[s.title]=rows
        return result
    finally: w.close()

def records(rows):
    for i,r in enumerate(rows[:30]):
        keys=[norm(x) for x in r]
        if any(x in keys for x in ('company','company name','employer','employer name','name','organization')):
            return [dict(zip(keys,r)) for r in rows[i+1:] if any(r)]
    raise ValueError('No company header found in first 30 rows.')
def pick(r,*keys): return next((str(r[k]).strip() for k in keys if r.get(k)), '')
def safe_url(s):
    try:
        p=urlparse(s); return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password
    except ValueError: return False

from ats_extra import detect_url as board, valid_token, discover

def detect_employer(c,e,loader=None):
    provider,token,url,note=discover(e['careers'],loader)
    if provider!='manual':
        with c: c.execute("UPDATE employers SET source=?,token=? WHERE name=? AND source='manual'",(provider,token,e['name']))
    return provider,token,note

def import_rows(c, rows, kind):
    setup_discovery(c); n=skipped=0
    with c:
        for r in records(rows):
            name=pick(r,'company','company name','employer','employer name','name','organization')
            if not name: skipped+=1; continue
            if kind=='employers':
                url=pick(r,'career url','careers url','career link','careers link','career site','careers','career page','career website','careers website','direct career link','job posting career site','career site url','careers page','career page url','career page link','direct career site','direct careers url','career application link','career site link','career job link','url','link','website','job posting url','best link','original')
                candidates=[url,pick(r,'best link'),pick(r,'original')]
                supported=next(((u,board(u)) for u in candidates if board(u)[0]!='manual'),None)
                if supported: url,(source,token)=supported
                else:
                    url=next((u for u in candidates if safe_url(u)), '')
                    source,token=board(url)
                explicit=pick(r,'source').lower(); t=pick(r,'token')
                if explicit in ADAPTERS and valid_token(explicit,t): source,token=explicit,t
                c.execute('''INSERT INTO employers VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET source=CASE WHEN excluded.source='manual' THEN employers.source ELSE excluded.source END,token=CASE WHEN excluded.source='manual' THEN employers.token ELSE excluded.token END,careers=CASE WHEN excluded.careers='' THEN employers.careers ELSE excluded.careers END''',(name,source,token,url if safe_url(url) else ''))
                desc=pick(r,'description','company description','descriptor','what the company does','company descriptor','company description 200 characters','200 character description','company profile'); c.execute('INSERT INTO employer_details VALUES(?,?) ON CONFLICT(name) DO UPDATE SET description=CASE WHEN excluded.description<>\'\' THEN excluded.description ELSE employer_details.description END',(name,desc))
            else:
                title=pick(r,'role','title','job title','position','position title'); applied=pick(r,'date applied','applied','application date','date'); status=pick(r,'result','status','application status'); url=pick(r,'url','job url','posting url','job posting url','application link','link')
                if not title: skipped+=1; continue
                if not applied and not status: skipped+=1; continue
                c.execute('INSERT INTO imported_history VALUES(?,?,?,?,?) ON CONFLICT(company,title,applied,url) DO UPDATE SET status=excluded.status',(name,title,applied,status,url))
            n+=1
    return n,skipped

def scan_board(c,e,adapter=None):
    if e['source'] not in ADAPTERS: raise ValueError('Unsupported career site')
    if not valid_token(e['source'],e['token']): raise ValueError('Invalid board token')
    p=current_profile(); listings=list((adapter or ADAPTERS[e['source']])(e['token'])); stamp=now()
    with c:
        c.execute('UPDATE jobs SET active=0 WHERE company=? AND source=?',(e['name'],e['source']))
        for jid,t,l,u,d in listings:
            score,reason=rank(t,l,d,p)
            c.execute('''INSERT INTO jobs(company,source,external_id,title,location,url,description,score,reason,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(company,source,external_id) DO UPDATE SET title=excluded.title,location=excluded.location,url=excluded.url,description=CASE WHEN excluded.description='' THEN jobs.description ELSE excluded.description END,score=CASE WHEN excluded.description='' AND jobs.description<>'' THEN jobs.score ELSE excluded.score END,reason=CASE WHEN excluded.description='' AND jobs.description<>'' THEN jobs.reason ELSE excluded.reason END,last_seen=excluded.last_seen,active=1''',(e['name'],e['source'],jid,t,l,u,d,score,reason,stamp,stamp))
        c.execute('INSERT INTO runs(company,time,result) VALUES(?,?,?)',(e['name'],stamp,f'OK {len(listings)}'))
    return len(listings)

def unified(c, max_age=30, minimum=45, profile=None):
    setup_discovery(c); p=profile or current_profile(); nowdt=datetime.now(timezone.utc)
    cutoff=nowdt-timedelta(days=max_age); reviews={r['key']:dict(r) for r in c.execute('SELECT * FROM discovery_review')}
    history=list(c.execute('SELECT * FROM imported_history'))+list(c.execute('SELECT * FROM history'))
    prior=set(); prior_urls=set()
    for h in history:
        if norm(h['status']) in ('not applied','skipped','saved','not interested','not submitted','withdrawn before applying'): continue
        prior.add((company_key(h['company']),norm(h['title'])))
        if h['url']: prior_urls.add(h['url'].rstrip('/'))
    from federal import setup_federal, expired
    setup_federal(c); federal={r['job_id']:dict(r) for r in c.execute('SELECT * FROM federal_details')}
    from active_search import setup as setup_search
    setup_search(c); search_meta={r['job_id']:dict(r) for r in c.execute('SELECT * FROM search_details')}
    result=[]
    for j in c.execute('SELECT * FROM jobs'):
        r=dict(j); r.update(key='career:'+str(j['id']),origin='career',email_date='',imported=j['first_seen'],evidence_date=j['last_seen'],availability='open' if j['active'] else 'closed')
        if j['source'] in ('adzuna','jobicy','himalayas','remotive','hackernews','structured'):
            r.update(origin='search',availability='unknown',evidence_date=search_meta.get(j['id'],{}).get('posted',''))
        if j['source']=='usajobs':
            meta=federal.get(j['id'],{}); r.update(closing_date=meta.get('closes',''),announcement=meta.get('announcement',''),grade=meta.get('grade',''),pay=meta.get('pay',''))
            if expired(r['closing_date'],nowdt): r['availability']='closed'
            elif not r['closing_date']: r['availability']='unknown'
        result.append(r)
    for j in c.execute('SELECT * FROM alert_jobs'):
        r=dict(j); dates=[date(x[0]) for x in c.execute('''SELECT m.received FROM alert_origins o JOIN mail_events m ON m.message_id=o.account||':'||o.message_id WHERE o.source=? AND o.external_id=?''',(j['source'],j['external_id']))]; dates=[d for d in dates if d and d<=nowdt+timedelta(days=1)]
        if not dates:
            old=c.execute('SELECT received FROM mail_events WHERE message_id=?',(j['message_id'],)).fetchone(); d=date(old[0]) if old else None; dates=[d] if d and d<=nowdt+timedelta(days=1) else []
        latest=max(dates).isoformat() if dates else ''
        r.update(key='alert:'+j['source']+':'+j['external_id'],origin='alert',email_date=latest,imported=j['seen'],evidence_date=latest,availability='unknown',description='',status='new'); result.append(r)
    # Canonical URL duplicate detection, plus conservative exact company/title/location grouping across sources.
    groups={}; urls={}; output=[]
    for r in result:
        r['company']=r.get('company') or ''; r['title']=r.get('title') or ''; r['location']=r.get('location') or ''; r['url']=r.get('url') or ''
        score,reason=rank(r['title'],r['location'],r['description'] or '',p)
        if re.search(r'\b(internships?|interns?)\b',r['title'],re.I): score,reason=0,'Excluded internship'
        rev=reviews.get(r['key'],{}); checked=rev.get('checked',''); checked_dt=date(checked)
        if r['origin'] in ('alert','search') and rev.get('availability') in ('open','closed'):
            r['availability']=rev['availability']
        r['status']=rev.get('status',r['status']) if r['origin'] in ('alert','search') else r['status']; r['score']=score; r['reason']=reason; r['checked']=checked
        evidence=date(r['evidence_date']); fresh=bool(evidence and evidence>=cutoff and evidence<=nowdt+timedelta(days=1)); verified=bool(checked_dt and checked_dt>=cutoff and checked_dt<=nowdt+timedelta(days=1)) if r['origin'] in ('alert','search') else fresh
        applied=(company_key(r['company']),norm(r['title'])) in prior or r['url'].rstrip('/') in prior_urls or r['status'] in ('submitted','rejected','interview','oa','offer','accepted','withdrawn')
        r['freshness']='recent' if fresh else 'stale' if evidence else 'unknown'; r['previously_applied']=applied
        r['eligible']=bool(score>=minimum and r['company'] and r['location'] and r['title']!='Unverified job alert' and not applied and r['availability']=='open' and verified and fresh and r['status'] in ('new','approved') and safe_url(r['url']))
        key=(company_key(r['company']),norm(r['title']),norm(r['location'])) if all((r['company'],r['title'],r['location'])) and r['title']!='Unverified job alert' else None
        url=r['url'].rstrip('/'); idx=urls.get(url) if url else None
        if idx is None and key and r['source']!='usajobs':
            candidate=groups.get(key)
            if candidate is not None and output[candidate]['source']!='usajobs': idx=candidate
        if idx is None:
            idx=len(output); r['sources']=r['source']; output.append(r)
        else:
            old=output[idx]; sources=', '.join(sorted(set(old['sources'].split(', ')+[r['source']]))); applied=old['previously_applied'] or r['previously_applied']; chosen=old if old['origin']=='career' or r['origin']!='career' else r; chosen['sources']=sources; chosen['previously_applied']=applied; chosen['eligible']=chosen['eligible'] and not applied; output[idx]=chosen
        if url: urls[url]=idx
        if key: groups[key]=idx
    return output
