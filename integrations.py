"""Local-only resume and Gmail ingestion. No email mutations or automatic applications."""
import base64, hashlib, json, re, shutil, os, time, random
from email.utils import parseaddr
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlparse, parse_qs
from jobsearch import ROOT, now, rank

SKILLS = ['Python','C#','C++','C','SQL','Java','JavaScript','TypeScript','PostgreSQL','Godot','Unity','Git','machine learning','software testing','simulation','HTML','CSS','Docker','Linux','React','Node.js','FastAPI','AWS','Azure','TensorFlow','PyTorch','MediaPipe','YOLO','REST','SQLite','Supabase','GDScript','Bash','PowerShell','MATLAB','Kubernetes','Spring Boot','Django','Flask']

def extract_resume(path):
    path=Path(path)
    if path.suffix.lower()=='.pdf':
        from pypdf import PdfReader
        return '\n'.join(p.extract_text() or '' for p in PdfReader(path).pages)
    if path.suffix.lower()=='.docx':
        from docx import Document
        d=Document(path)
        return '\n'.join([p.text for p in d.paragraphs]+[c.text for t in d.tables for r in t.rows for c in r.cells])
    if path.suffix.lower() in ('.txt','.md'): return path.read_text(encoding='utf-8-sig')
    raise ValueError('Supported formats: PDF, DOCX, TXT, MD')

def current_profile():
    p=json.loads((ROOT/'profile.json').read_text())
    active=ROOT/'private'/'active_resume.json'
    if active.exists(): p['skills']=json.loads(active.read_text())['detected_skills']
    return p

def ingest_resume(path,c):
    path=Path(path); raw=path.read_bytes(); text=extract_resume(path)
    if len(text.strip())<40: raise ValueError('No usable resume text; scanned PDFs need a text layer.')
    digest=hashlib.sha256(raw).hexdigest(); folder=ROOT/'private'; folder.mkdir(exist_ok=True)
    target=folder/(digest+path.suffix.lower()); target.write_bytes(raw)
    skills=[s for s in SKILLS if re.search(r'(?<![\w+#])'+re.escape(s)+r'(?![\w+#])',text,re.I if s!='C' else 0)]
    info={'sha256':digest,'filename':path.name,'path':str(target.relative_to(ROOT)),'uploaded_at':now(),'detected_skills':skills,'text':text}
    p=json.loads((ROOT/'profile.json').read_text()); p['skills']=skills
    with c:
        for r in c.execute('SELECT id,title,location,description FROM jobs').fetchall():
            score,reason=rank(r['title'],r['location'],r['description'],p)
            c.execute('UPDATE jobs SET score=?,reason=? WHERE id=?',(score,reason,r['id']))
    tmp=folder/'active_resume.tmp'; tmp.write_text(json.dumps(info,indent=2),encoding='utf-8'); tmp.replace(folder/'active_resume.json')
    return {k:v for k,v in info.items() if k!='text'}

class Links(HTMLParser):
    def __init__(self): super().__init__(); self.links=[]; self.href=None; self.parts=[]
    def handle_starttag(self,t,attrs):
        if t=='a': self.href=dict(attrs).get('href'); self.parts=[]
    def handle_data(self,d):
        if self.href: self.parts.append(d)
    def handle_endtag(self,t):
        if t=='a' and self.href:
            self.links.append((self.href,' '.join(' '.join(self.parts).split()))); self.href=None

from alert_parser import canonical_job, parse_alerts, PLACEHOLDER

def alert_links(html):
    for source,jid,url,title,company,location in parse_alerts(html):
        yield source,jid,url,title

def classify(subject,snippet):
    t=(subject+' '+snippet).lower()
    for kind,pattern in [('rejected',r'unfortunately|not moving forward|not selected|other candidates'),('oa',r'online assessment|coding assessment|complete.{0,30}assessment'),('interview',r'schedule.{0,30}interview|interview invitation|invite.{0,30}interview'),('offer',r'offer of employment|job offer'),('submitted',r'thank you for applying|application received|application confirmation|thank you for your application|successfully submitted.{0,40}application')]:
        if re.search(pattern,t): return kind
    return 'review'

def token_path(account):
    return ROOT/'private'/('gmail_'+hashlib.sha256(account.lower().encode()).hexdigest()[:24]+'.json')

def accounts():
    folder=ROOT/'private'; path=folder/'gmail_accounts.json'
    return json.loads(path.read_text()) if path.exists() else []

def save_private(path, data):
    path.parent.mkdir(exist_ok=True)
    tmp=path.with_suffix('.tmp'); tmp.write_text(data,encoding='utf-8'); os.chmod(tmp,0o600); tmp.replace(path)

def gmail_service(account=None, interactive=False, legacy=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    scopes=['https://www.googleapis.com/auth/gmail.readonly']; folder=ROOT/'private'; folder.mkdir(exist_ok=True)
    token=folder/'gmail_token.json' if legacy or not account else token_path(account)
    creds=Credentials.from_authorized_user_file(str(token),scopes) if token.exists() else None
    if creds and not creds.valid and creds.refresh_token:
        try: creds.refresh(Request())
        except Exception:
            if not interactive: raise RuntimeError('Authorization expired or revoked; reconnect this account in Settings.') from None
            creds=None
    if not creds or not creds.valid:
        if not interactive: raise RuntimeError('Account not connected; authorize in Settings.')
        options={'prompt':'consent select_account','access_type':'offline'}
        if account: options['login_hint']=account
        creds=InstalledAppFlow.from_client_secrets_file(str(folder/'credentials.json'),scopes).run_local_server(port=0,**options)
    service=build('gmail','v1',credentials=creds,cache_discovery=False)
    actual=service.users().getProfile(userId='me').execute()['emailAddress'].lower()
    if not creds.refresh_token: raise RuntimeError('No refresh token returned; reconnect and grant offline access.')
    if account and actual!=account.lower(): raise ValueError('Wrong Google account selected: '+actual)
    save_private(token_path(actual),creds.to_json())
    save_private(folder/'gmail_accounts.json',json.dumps(sorted(set(accounts()+[actual]))))
    return service,actual

def connect_account(account):
    return gmail_service(account.strip().lower(),interactive=True)[1]

def migrate_legacy():
    return gmail_service(legacy=True)[1]

def disconnect_account(account):
    token_path(account).unlink(missing_ok=True)
    save_private(ROOT/'private'/'gmail_accounts.json',json.dumps([a for a in accounts() if a!=account]))

def sync_all(c,days=30,limit=1000,progress=None,cancel=None,refresh_alerts=False):
    results={}
    for account in accounts():
        if cancel and cancel(): break
        try: results[account]=sync_mail(c,days,limit,account=account,progress=progress,cancel=cancel,refresh_alerts=refresh_alerts)
        except Exception as e: results[account]={'error':str(e)}
    return results

class SyncCancelled(Exception): pass

class GmailRateLimited(RuntimeError):
    pass

class GmailRequests:
    """Pace all mailbox requests; retry only transient quota/server errors."""
    def __init__(self, interval=0.75, sleep=time.sleep, clock=time.monotonic):
        self.interval=interval; self.sleep=sleep; self.clock=clock; self.last=None; self.cancel=None; self.progress=None
    def wait(self, seconds, retry=False):
        if not self.cancel and not self.progress:
            self.sleep(seconds); return
        while seconds>0:
            if self.cancel and self.cancel(): raise SyncCancelled()
            if retry and self.progress: self.progress(retry_seconds=round(seconds,1))
            step=min(0.5,seconds); self.sleep(step); seconds-=step
    def execute(self, request):
        for attempt in range(8):
            if self.cancel and self.cancel(): raise SyncCancelled()
            if self.last is not None:
                self.wait(max(0,self.interval-(self.clock()-self.last)))
            self.last=self.clock()
            try: return request.execute()
            except Exception as exc:
                resp=getattr(exc,'resp',None); status=getattr(resp,'status',None)
                detail=str(exc).lower()
                quota=status==429 or (status==403 and any(x in detail for x in ('ratelimitexceeded','quota exceeded','user rate limit')))
                if not quota and status not in (500,502,503,504): raise
                if attempt==7:
                    if quota: raise GmailRateLimited('Gmail quota still exceeded; previously saved messages are retained.') from exc
                    raise
                delay=min(64,2**attempt)+random.random()
                try: delay=max(delay,float(resp.get('retry-after',0)))
                except (AttributeError,ValueError,TypeError): pass
                self.wait(delay,retry=True)

def bodies(part,service,mid,requests):
    if part.get('mimeType') in ('text/html','text/plain') and not part.get('filename'):
        b=part.get('body',{}); data=b.get('data')
        if not data and b.get('attachmentId'): data=requests.execute(service.users().messages().attachments().get(userId='me',messageId=mid,id=b['attachmentId'])).get('data')
        if data: yield base64.urlsafe_b64decode(data+'='*(-len(data)%4)).decode('utf-8',errors='replace')
    for child in part.get('parts',[]): yield from bodies(child,service,mid,requests)

def setup(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS mail_events(message_id TEXT PRIMARY KEY, sender TEXT, subject TEXT, kind TEXT, received TEXT, reviewed INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS alert_jobs(source TEXT,external_id TEXT,url TEXT,title TEXT,message_id TEXT,seen TEXT, PRIMARY KEY(source,external_id)); CREATE TABLE IF NOT EXISTS mail_sync(account TEXT PRIMARY KEY, last_sync TEXT, result TEXT); CREATE TABLE IF NOT EXISTS mail_seen(account TEXT,message_id TEXT,PRIMARY KEY(account,message_id)); CREATE TABLE IF NOT EXISTS alert_origins(source TEXT,external_id TEXT,account TEXT,message_id TEXT,PRIMARY KEY(source,external_id,account,message_id)); CREATE TABLE IF NOT EXISTS history(company TEXT,title TEXT,status TEXT,applied TEXT,url TEXT,PRIMARY KEY(company,title,applied));''')
    if 'account' not in [r[1] for r in c.execute('PRAGMA table_info(mail_events)')]:
        c.execute("ALTER TABLE mail_events ADD COLUMN account TEXT DEFAULT 'legacy / unknown'")
    for column in ("company","location"):
        if column not in [r[1] for r in c.execute("PRAGMA table_info(alert_jobs)")]:
            c.execute(f"ALTER TABLE alert_jobs ADD COLUMN {column} TEXT DEFAULT ''")
    c.commit()

def relevant_mail(sender,subject,snippet):
    address=parseaddr(sender)[1].lower(); domain=address.rsplit('@',1)[-1]; t=(subject+' '+snippet).lower()
    if address in ('notifications@github.com','noreply@github.com','noreply@email.openai.com'): return False
    if any(domain==x or domain.endswith('.'+x) for x in ('linkedin.com','indeed.com','indeed.co.uk','indeed.ca','indeed.com.au')): return True
    return bool(re.search(r'\b(job application|your application|application (?:for|to|received|status|confirmation)|thank you for applying|applied for|talent acquisition|recruiter|interview (?:invitation|request)|(?:coding|online) assessment|offer of employment|successfully submitted.{0,40}application)\b',t+' '+sender.lower()))

def sync_mail(c,days=30,limit=1000,service=None,account=None,requests=None,progress=None,cancel=None,refresh_alerts=False):
    setup(c)
    if service is None: service,account=gmail_service(account,interactive=False)
    account=account or service.users().getProfile(userId='me').execute()['emailAddress'].lower()
    api=service.users().messages(); page=None; count=found=retained=scanned=done=0
    requests=requests or GmailRequests(); started=time.monotonic(); pending=[]; listed=set(); more=False; cancelled=False
    def emit(**extra):
        if progress: progress(dict(account=account,phase='processing',done=done,total=len(pending),scanned=scanned,fetched=count,found=found,elapsed=time.monotonic()-started,**extra))
    requests.cancel=cancel; requests.progress=(lambda **kw: emit(**kw)) if progress else None
    query=f'newer_than:{days}d {{from:linkedin.com from:indeed.com subject:application subject:interview subject:assessment subject:recruiter subject:offer subject:position subject:opportunity}}'
    if refresh_alerts: query=f'newer_than:{days}d {{from:linkedin.com from:indeed.com}}'
    try:
        while True:
            if cancel and cancel(): raise SyncCancelled()
            if progress: progress(dict(account=account,phase='listing',scanned=scanned,done=0,total=None))
            resp=requests.execute(api.list(userId='me',q=query,maxResults=min(100,limit),pageToken=page))
            for item in resp.get('messages',[]):
                mid=item['id']
                if mid in listed: continue
                listed.add(mid); scanned+=1
                if not refresh_alerts and c.execute('SELECT 1 FROM mail_seen WHERE account=? AND message_id=?',(account,mid)).fetchone(): continue
                if len(pending)<limit: pending.append(mid)
                else: more=True
            page=resp.get('nextPageToken')
            if len(pending)>=limit:
                more=more or bool(page); break
            if not page: break
        started=time.monotonic(); emit()
        for mid in pending:
            if cancel and cancel(): raise SyncCancelled()
            msg=requests.execute(api.get(userId='me',id=mid,format='full')); count+=1
            payload=msg['payload']; h={x['name'].lower():x['value'] for x in payload.get('headers',[])}
            subject=h.get('subject',''); sender=h.get('from',''); snippet=msg.get('snippet',''); key=account+':'+mid
            relevant=relevant_mail(sender,subject,snippet)
            links=[link for body in bodies(payload,service,mid,requests) for link in parse_alerts(body)] if relevant else []
            with c:
                claim=c.execute('INSERT INTO mail_seen(account,message_id) VALUES(?,?) ON CONFLICT(account,message_id) DO NOTHING',(account,mid))
                if (claim.rowcount or refresh_alerts) and relevant:
                    event=c.execute('INSERT OR IGNORE INTO mail_events(message_id,sender,subject,kind,received,account) VALUES(?,?,?,?,?,?)',(key,sender,subject,classify(subject,snippet),h.get('date',''),account)); retained+=event.rowcount
                    for source,jid,url,title,company,location in links:
                        c.execute("""INSERT INTO alert_jobs(source,external_id,url,title,message_id,seen,company,location) VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(source,external_id) DO UPDATE SET title=CASE WHEN alert_jobs.title IN ('','Unverified job alert') THEN excluded.title ELSE alert_jobs.title END,
                        company=CASE WHEN coalesce(alert_jobs.company,'')='' THEN excluded.company ELSE alert_jobs.company END,
                        location=CASE WHEN coalesce(alert_jobs.location,'')='' THEN excluded.location ELSE alert_jobs.location END""",(source,jid,url,title,key,now(),company,location))
                        c.execute('INSERT OR IGNORE INTO alert_origins VALUES(?,?,?,?)',(source,jid,account,mid)); found+=1
            done+=1; emit()
    except SyncCancelled: cancelled=True
    result={'messages_examined':scanned,'new_messages_fetched':count,'new_relevant_messages':retained,'job_links_seen':found,'more_pages':more or cancelled,'cancelled':cancelled}
    with c: c.execute('INSERT OR REPLACE INTO mail_sync VALUES(?,?,?)',(account,now(),json.dumps(result)))
    return result
