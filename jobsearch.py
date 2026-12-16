"""Local job discovery and review queue. Python 3.10+, standard library only."""
import argparse, csv, json, re, sqlite3, time, os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urlparse
from datetime import datetime, timezone
from html.parser import HTMLParser
ROOT=Path(__file__).resolve().parent
class Plain(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self,d): self.parts.append(d)
def plain(s):
    p=Plain(); p.feed(s or ''); return ' '.join(p.parts)
def fetch(url,headers=None):
    with urlopen(Request(url,headers={'User-Agent':'PersonalJobMonitor/0.1',**(headers or {})}),timeout=25) as r: return json.load(r)
def greenhouse(token):
    for j in fetch(f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true')['jobs']:
        yield str(j['id']),j['title'],j.get('location',{}).get('name',''),j['absolute_url'],plain(j.get('content'))
def lever(token):
    for j in fetch(f'https://api.lever.co/v0/postings/{token}?mode=json'):
        yield j['id'],j['text'],j.get('categories',{}).get('location',''),j['hostedUrl'],plain(j.get('descriptionPlain') or j.get('description'))
def ashby(token):
    for j in fetch(f'https://api.ashbyhq.com/posting-api/job-board/{token}')['jobs']:
        yield j['id'],j['title'],j.get('location',''),j['jobUrl'],plain(j.get('descriptionPlain') or j.get('descriptionHtml'))
from ats_extra import smartrecruiters, recruitee, workable, workday, valid_token
ADAPTERS={'greenhouse':greenhouse,'lever':lever,'ashby':ashby,'smartrecruiters':smartrecruiters,'recruitee':recruitee,'workable':workable,'workday':workday}
def now(): return datetime.now(timezone.utc).isoformat()
def db():
    c=sqlite3.connect(ROOT/'jobs.sqlite3'); c.row_factory=sqlite3.Row
    c.executescript('''CREATE TABLE IF NOT EXISTS employers(name TEXT PRIMARY KEY, source TEXT NOT NULL, token TEXT, careers TEXT); CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, company TEXT, source TEXT, external_id TEXT, title TEXT, location TEXT, url TEXT, description TEXT, score INTEGER, reason TEXT, status TEXT DEFAULT 'new', first_seen TEXT, last_seen TEXT, active INTEGER DEFAULT 1, UNIQUE(company,source,external_id)); CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, company TEXT, time TEXT, result TEXT);'''); return c
def rank(title,location,description,p):
    t=title.lower(); l=location.lower(); d=description.lower(); reasons=[]
    if any(re.search(r'\b'+re.escape(x)+r'\b',t) for x in p['excluded_titles']): return 0,'Excluded seniority/title'
    if any(re.search(r'\b'+re.escape(x.lower())+r'\b',l) for x in p['excluded_locations']): return 0,'Excluded location; verify if multi-location'
    matches=[x for x in p['role_keywords'] if x.lower() in t]
    if not matches: return 0,'No target role keyword'
    score=45; reasons.append('Role: '+', '.join(matches))
    skills=[x for x in p['skills'] if re.search(r'(?<!\w)'+re.escape(x.lower())+r'(?!\w)',d)]
    score+=min(30,len(skills)*6); reasons.append('Skills: '+', '.join(skills))
    if re.search(r'\b(junior|associate|entry.level|new grad|graduate|engineer i|developer i)\b',t): score+=20; reasons.append('Entry-level title')
    if re.search(r'\b(?:[3-9]|\d{2,})\+?\s+years?\b',d): score-=20; reasons.append('Experience requirement needs review')
    if 'gpa' in d: reasons.append('GPA requirement needs review')
    if 'clearance' in d: reasons.append('Clearance requirement needs review')
    return max(0,min(100,score)), '; '.join(reasons)
def main():
    from integrations import current_profile, ingest_resume, sync_mail, setup, sync_all
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest='cmd',required=True)
    imp=sub.add_parser('import'); imp.add_argument('csv'); sub.add_parser('scan'); q=sub.add_parser('queue'); q.add_argument('--min-score',type=int,default=55); q.add_argument('--output',default='application_queue.csv'); s=sub.add_parser('status'); s.add_argument('id',type=int); s.add_argument('value',choices=['new','approved','submitted','rejected','interview','oa','skipped']); sub.add_parser('report'); r=sub.add_parser('resume'); r.add_argument('path'); m=sub.add_parser('mail-sync'); m.add_argument('--days',type=int,default=30); m.add_argument('--limit',type=int,default=1000); sub.add_parser('alerts'); sub.add_parser('mail-events'); a=ap.parse_args(); c=db()
    if a.cmd=='resume': print(json.dumps(ingest_resume(a.path,c),indent=2))
    elif a.cmd=='mail-sync': print(json.dumps(sync_all(c,a.days,a.limit),indent=2))
    elif a.cmd in ('alerts','mail-events'):
        setup(c)
        for row in c.execute('SELECT * FROM '+('alert_jobs' if a.cmd=='alerts' else 'mail_events')): print(json.dumps(dict(row)))
    elif a.cmd=='import':
        with open(a.csv,encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f): c.execute('INSERT INTO employers VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET source=excluded.source,token=excluded.token,careers=excluded.careers',(r['name'],r['source'].strip().lower(),r.get('token',''),r.get('careers','')))
        c.commit(); print('Employers:',c.execute('SELECT count(*) FROM employers').fetchone()[0])
    elif a.cmd=='scan':
        p=current_profile();
        for e in c.execute('SELECT * FROM employers').fetchall():
            try:
                if e['source'] not in ADAPTERS: raise ValueError('Unsupported source; manual review')
                if not valid_token(e['source'],e['token']): raise ValueError('Invalid board token')
                jobs=list(ADAPTERS[e['source']](e['token'])); stamp=now()
                with c:
                    c.execute('UPDATE jobs SET active=0 WHERE company=? AND source=?',(e['name'],e['source']))
                    for jid,t,l,u,d in jobs:
                        score,reason=rank(t,l,d,p)
                        c.execute('''INSERT INTO jobs(company,source,external_id,title,location,url,description,score,reason,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(company,source,external_id) DO UPDATE SET title=excluded.title,location=excluded.location,url=excluded.url,description=CASE WHEN excluded.description='' THEN jobs.description ELSE excluded.description END,score=CASE WHEN excluded.description='' AND jobs.description<>'' THEN jobs.score ELSE excluded.score END,reason=CASE WHEN excluded.description='' AND jobs.description<>'' THEN jobs.reason ELSE excluded.reason END,last_seen=excluded.last_seen,active=1''',(e['name'],e['source'],jid,t,l,u,d,score,reason,stamp,stamp))
                    c.execute('INSERT INTO runs(company,time,result) VALUES(?,?,?)',(e['name'],stamp,f'OK {len(jobs)}'))
                print(e['name'],len(jobs))
            except Exception as ex:
                c.execute('INSERT INTO runs(company,time,result) VALUES(?,?,?)',(e['name'],now(),f'ERROR {ex}')); c.commit(); print(e['name'],ex)
            time.sleep(1)
    elif a.cmd=='queue':
        from discovery import unified
        setup(c)
        fields=['key','company','title','location','url','score','reason','status','evidence_date']
        rows=[r for r in unified(c,30,a.min_score) if r['eligible']]
        with open(a.output,'w',newline='',encoding='utf-8-sig') as f:
            w=csv.writer(f); w.writerow(fields); w.writerows([["'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v for v in (r.get(k,'') for k in fields)] for r in rows])
        print(f'Exported {len(rows)} jobs to {a.output}')
    elif a.cmd=='status':
        cur=c.execute('UPDATE jobs SET status=? WHERE id=?',(a.value,a.id)); c.commit(); print('Updated' if cur.rowcount else 'Unknown ID')
    else:
        for r in c.execute('SELECT status,active,count(*) n FROM jobs GROUP BY status,active'): print(dict(r))
        for r in c.execute('SELECT company,time,result FROM runs ORDER BY id DESC LIMIT 20'): print(dict(r))
if __name__=='__main__': main()
