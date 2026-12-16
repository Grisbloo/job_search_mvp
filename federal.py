"""USAJobs public search integration; search absence is not closure evidence."""
import json, os, re, time
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse
from jobsearch import ROOT, fetch, plain, now, rank
from integrations import current_profile
DEFAULT_QUERIES=['Computer Scientist','Software Engineer','Information Technology Specialist','Computer Engineer','Software Developer']
CONFIG=ROOT/'private'/'usajobs.json'

def config():
    path=ROOT/'private'/'usajobs.json'
    data=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return {'email':os.getenv('USAJOBS_EMAIL',data.get('email','')), 'key':os.getenv('USAJOBS_API_KEY',data.get('key','')), 'queries':data.get('queries',DEFAULT_QUERIES), 'location':data.get('location',''), 'pages':data.get('pages',3)}

def configured():
    x=config(); return bool(x['email'] and x['key'])

def save_config(email,key,queries,location,pages):
    old=config(); data={'email':email.strip(),'key':key.strip() or old['key'],'queries':list(dict.fromkeys(q.strip() for q in queries if q.strip())),'location':location.strip(),'pages':int(pages)}
    if not data['email'] or not data['key'] or not data['queries'] or not 1<=data['pages']<=20: raise ValueError('Email, API key, search terms and 1–20 pages required')
    path=ROOT/'private'/'usajobs.json'; path.parent.mkdir(exist_ok=True); tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(data,indent=2),encoding='utf-8'); os.chmod(tmp,0o600); tmp.replace(path)

def setup_federal(c):
    c.execute('CREATE TABLE IF NOT EXISTS federal_details(job_id INTEGER PRIMARY KEY, announcement TEXT, opens TEXT, closes TEXT, agency TEXT, grade TEXT, pay TEXT, retrieved TEXT)'); c.commit()

def text(v):
    if isinstance(v,list): return '\n'.join(text(x) for x in v)
    return plain(v) if isinstance(v,str) else ''

def parse_item(item):
    j=item['MatchedObjectDescriptor']; d=j.get('UserArea',{}).get('Details',{}) or {}; jid=str(item['MatchedObjectId']); url=j['PositionURI']; p=urlparse(url)
    if p.scheme!='https' or p.hostname not in ('www.usajobs.gov','usajobs.gov') or p.username or p.password: raise ValueError('Unexpected official posting URL')
    title=j['PositionTitle']; agency=j.get('OrganizationName') or j.get('DepartmentName') or ''; loc=j.get('PositionLocationDisplay') or ', '.join(x.get('LocationName','') for x in j.get('PositionLocation',[]));
    if d.get('RemoteIndicator') is True: loc=(loc+'; Remote').strip('; ')
    desc='\n\n'.join(k+': '+v for k,v in [('Summary',text(d.get('JobSummary'))),('Duties',text(d.get('MajorDuties'))),('Qualifications',text(j.get('QualificationSummary'))),('Requirements',text(d.get('Requirements'))),('Education',text(d.get('Education'))),('Who may apply',text(d.get('WhoMayApply',{}).get('Name') if isinstance(d.get('WhoMayApply'),dict) else d.get('WhoMayApply')))] if v)
    grade='; '.join(str(x.get('Code','')) for x in j.get('JobGrade',[]) if isinstance(x,dict)); pay='; '.join(f"{x.get('MinimumRange','')}–{x.get('MaximumRange','')} {x.get('RateIntervalCode','')}" for x in j.get('PositionRemuneration',[]))
    return dict(jid=jid,title=title,agency=agency,location=loc,url=url,description=desc,announcement=j.get('PositionID',''),opens=j.get('PublicationStartDate') or j.get('PositionStartDate',''),closes=j.get('ApplicationCloseDate') or j.get('PositionEndDate',''),grade=grade,pay=pay)

def expired(value,at=None):
    if not value: return False
    try:
        from zoneinfo import ZoneInfo
        # USAJobs dates without an offset are interpreted in Eastern time; date-only closes at end of day.
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
        if len(value)==10: dt=dt.replace(hour=23,minute=59,second=59)
        if dt.tzinfo is None:
            try: dt=dt.replace(tzinfo=ZoneInfo('America/New_York'))
            except Exception:
                from datetime import timedelta
                dt=dt.replace(tzinfo=timezone(timedelta(hours=-5))) # conservative latest Eastern offset if tzdata unavailable
        return dt < (at or datetime.now(timezone.utc))
    except (ValueError,TypeError): return False

def search(c, cancel=lambda:False, progress=lambda x:None, loader=None):
    cfg=config(); setup_federal(c)
    if not cfg['email'] or not cfg['key']: raise ValueError('Configure USAJobs credentials in Settings')
    loader=loader or fetch; profile=current_profile(); seen=set(); pages=0; errors=[]; truncated=[]
    for i,q in enumerate(cfg['queries']):
        if cancel(): break
        for page in range(1,int(cfg['pages'])+1):
            if cancel(): break
            progress(dict(task='federal',company=q,done=i,total=len(cfg['queries']),page=page))
            params={'Keyword':q,'WhoMayApply':'Public','ResultsPerPage':100,'Page':page,'Fields':'Full'}
            if cfg['location']: params['LocationName']=cfg['location']
            try:
                result=loader('https://data.usajobs.gov/api/Search?'+urlencode(params),{'User-Agent':cfg['email'],'Authorization-Key':cfg['key'],'Host':'data.usajobs.gov','Accept':'application/json'})['SearchResult']
                items=result['SearchResultItems']; total=int(result['SearchResultCountAll'])
                if not isinstance(items,list) or (not items and (page-1)*100<total): raise ValueError('Incomplete federal search page')
                parsed=[parse_item(x) for x in items]; stamp=now()
                with c:
                    for r in parsed:
                        if not r['agency']: continue
                        # Update by federal control number even when agency display name changes.
                        existing=c.execute("SELECT id,company FROM jobs WHERE source='usajobs' AND external_id=?",(r['jid'],)).fetchone()
                        company=existing['company'] if existing else r['agency']; score,reason=rank(r['title'],r['location'],r['description'],profile)
                        c.execute('''INSERT INTO jobs(company,source,external_id,title,location,url,description,score,reason,first_seen,last_seen,active) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(company,source,external_id) DO UPDATE SET title=excluded.title,location=excluded.location,url=excluded.url,description=excluded.description,score=excluded.score,reason=excluded.reason,last_seen=excluded.last_seen,active=excluded.active''',(company,'usajobs',r['jid'],r['title'],r['location'],r['url'],r['description'],score,reason,stamp,stamp,int(not expired(r['closes']))))
                        pk=c.execute("SELECT id FROM jobs WHERE company=? AND source='usajobs' AND external_id=?",(company,r['jid'])).fetchone()[0]
                        c.execute('INSERT OR REPLACE INTO federal_details VALUES(?,?,?,?,?,?,?,?)',(pk,r['announcement'],r['opens'],r['closes'],r['agency'],r['grade'],r['pay'],stamp)); seen.add(r['jid'])
                pages+=1
                if page*100>=total: break
                if page==int(cfg['pages']): truncated.append(q)
            except Exception as exc:
                # Do not expose request credentials or bodies in run logs.
                errors.append({'query':q,'page':page,'error':type(exc).__name__}); break
            if loader is fetch: time.sleep(.5)
        progress(dict(task='federal',company=q,done=i+1,total=len(cfg['queries'])))
    return {'jobs':len(seen),'pages':pages,'errors':errors,'truncated_queries':truncated}
