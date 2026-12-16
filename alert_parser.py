"""Conservative extraction from email contents only; never follows tracking links."""
import re
from html.parser import HTMLParser
from urllib.parse import urlparse, parse_qs, unquote

PLACEHOLDER='Unverified job alert'

def clean(s): return ' '.join(s.split())
def canonical_job(url, depth=0):
    if depth>3: return None
    try:
        u=urlparse(url); host=(u.hostname or '').lower(); q=parse_qs(u.query)
        if u.scheme!='https' or u.username or u.password: return None
        linkedin=host=='linkedin.com' or host.endswith('.linkedin.com')
        indeed=any(host==d or host.endswith('.'+d) for d in ('indeed.com','indeed.co.uk','indeed.ca','indeed.com.au'))
        if linkedin:
            m=re.search(r'/jobs/view/(?:[^/]*-)?(\d+)(?:/|$)',u.path)
            jid=m.group(1) if m else (q.get('currentJobId') or [None])[0]
            if jid and jid.isdigit(): return 'linkedin',jid,'https://www.linkedin.com/jobs/view/'+jid+'/'
        if indeed:
            jid=(q.get('jk') or q.get('vjk') or [None])[0]
            if jid and re.fullmatch(r'[A-Za-z0-9]+',jid): return 'indeed',jid,'https://'+host.removeprefix('www.')+'/viewjob?jk='+jid
        if linkedin or indeed:
            for k in ('url','redirect','redirectUrl','target','destination','u','dest'):
                for v in q.get(k,[]):
                    result=canonical_job(unquote(v),depth+1)
                    if result: return result
    except (ValueError,TypeError): pass
    return None

class EmailLines(HTMLParser):
    def __init__(self):
        super().__init__(); self.lines=[]; self.parts=[]; self.links=[]; self.anchor=None; self.hidden=0
    def flush(self):
        s=clean(' '.join(self.parts)); self.parts=[]
        if s: self.lines.append(s)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('script','style'): self.hidden+=1
        if self.hidden: return
        if tag in ('p','div','td','tr','br','li','h1','h2','h3','h4'): self.flush()
        if tag=='a':
            self.flush(); self.anchor=(a.get('href',''),len(self.lines),[])
        if tag=='img' and self.anchor and a.get('alt'): self.anchor[2].append(a['alt'])
    def handle_data(self,d):
        if self.hidden: return
        self.parts.append(d)
        if self.anchor: self.anchor[2].append(d)
    def handle_endtag(self,tag):
        if tag in ('script','style'): self.hidden=max(0,self.hidden-1); return
        if self.hidden: return
        if tag=='a' and self.anchor:
            url,i,parts=self.anchor; self.links.append((url,i,clean(' '.join(parts)))); self.anchor=None; self.flush()
        if tag in ('p','div','td','tr','li','h1','h2','h3','h4'): self.flush()

def useful(s):
    return bool(s and len(s)<=180 and not re.match(r'^(?:view|see|apply|learn|search|find|save|click|unsubscribe|job alert|recommended|new jobs|more jobs|logo|image|https?://)(?:\b|$)',s,re.I))

def parse_alerts(body):
    p=EmailLines(); p.feed(body); p.flush()
    # Plain-text links are supported, but nearby unlabeled text is not treated as a company.
    links=p.links[:]
    for m in re.finditer(r'https://[^\s<>"\']+',body):
        url=m.group().rstrip('.,;)')
        if not any(url==x[0] for x in links): links.append((url,-1,''))
    records={}
    for n,(url,i,label) in enumerate(links):
        job=canonical_job(url)
        if not job: continue
        title=label if useful(label) else ''; company=''; location=''
        # Explicit labels and LinkedIn's common company · location line.
        end=min([j for u,j,l in links[n+1:] if j>i and canonical_job(u) and canonical_job(u)[:2]!=job[:2]] or [i+5])
        if i>=0:
            nearby=p.lines[i+1:min(end,i+5)]
            for line in nearby:
                if re.match(r'^(company|employer)\s*:',line,re.I): company=clean(line.split(':',1)[1])
                elif re.match(r'^location\s*:',line,re.I): location=clean(line.split(':',1)[1])
                elif not company and title and ' · ' in line:
                    a,b=line.split(' · ',1)
                    if useful(a) and useful(b): company,location=a,b
                elif title and not company and useful(line) and len(nearby)>1 and line==nearby[0] and re.search(r'(?:,\s*[A-Z]{2}\b|\bRemote\b|\bHybrid\b|\bOn-site\b)',nearby[1]):
                    company,location=line,nearby[1]
                elif not title and re.match(r'^(job title|role)\s*:',line,re.I): title=clean(line.split(':',1)[1])
        if title and ' at ' in title and not company:
            title,company=title.rsplit(' at ',1)
        old=records.get(job[:2],(*job,PLACEHOLDER,'',''))
        records[job[:2]]=(*job,title or old[3],company or old[4],location or old[5])
    return list(records.values())
