"""Public posting feeds. Fail closed on incomplete or malformed responses."""
import re, json, time
from urllib.parse import urlparse, urljoin, quote, parse_qs
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener
from html.parser import HTMLParser
import socket, ipaddress

def slug(s): return bool(re.fullmatch(r'[A-Za-z0-9_-]+',s or ''))
def workday_parts(token):
    parts=token.split(':')
    if len(parts)!=2 or not re.fullmatch(r'[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com',parts[0]) or not slug(parts[1]): raise ValueError('Invalid Workday board')
    return parts

def valid_token(provider,token):
    if provider=='workday':
        try: workday_parts(token); return True
        except ValueError: return False
    return slug(token)

def detect_url(url):
    try:
        p=urlparse(url); h=p.hostname or ''; s=p.path.strip('/').split('/'); q=parse_qs(p.query)
        if p.scheme!='https' or p.username or p.password: return 'manual',''
        provider,token='manual',''
        if h in ('boards.greenhouse.io','job-boards.greenhouse.io'): provider,token='greenhouse',q.get('for',[s[0]])[0] if s[0]=='embed' else s[0]
        elif h=='boards-api.greenhouse.io' and s[:2]==['v1','boards'] and len(s)>2: provider,token='greenhouse',s[2]
        elif h=='jobs.lever.co': provider,token='lever',s[0]
        elif h=='jobs.ashbyhq.com': provider,token='ashby',s[0]
        elif h=='jobs.smartrecruiters.com': provider,token='smartrecruiters',s[0]
        elif h=='careers.smartrecruiters.com': provider,token='smartrecruiters',s[0]
        elif h.endswith('.recruitee.com') and h.count('.')==2: provider,token='recruitee',h.split('.')[0]
        elif h=='apply.workable.com': provider,token='workable',s[0] if s[0]!='j' else ''
        elif re.fullmatch(r'[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com',h):
            if re.fullmatch(r'[a-z]{2}[-_][A-Za-z]{2}',s[0]): s=s[1:]
            if s and s[0] not in ('job','wday',''): provider,token='workday',h+':'+s[0]
        return (provider,token) if valid_token(provider,token) else ('manual','')
    except (ValueError,IndexError): return 'manual',''

def get_json(url,payload=None):
    headers={'User-Agent':'PersonalJobMonitor/0.7','Accept':'application/json'}
    if payload is not None: headers['Content-Type']='application/json'
    with urlopen(Request(url,data=None if payload is None else json.dumps(payload).encode(),headers=headers),timeout=25) as r: return json.load(r)

def text_html(s):
    from jobsearch import plain
    return plain(s or '')

def smartrecruiters(token):
    base=f'https://api.smartrecruiters.com/v1/companies/{token}/postings'; offset=0; seen=set()
    while True:
        data=get_json(f'{base}?limit=100&offset={offset}'); items=data['content']; total=int(data['totalFound'])
        if not isinstance(items,list) or (not items and offset<total): raise ValueError('Incomplete SmartRecruiters page')
        for j in items:
            jid=str(j['id']); loc=j.get('location') or {}
            if jid in seen: raise ValueError('Repeated posting during pagination')
            seen.add(jid)
            yield jid,j['name'],', '.join(str(loc[k]) for k in ('city','region','country') if loc.get(k)),f'https://jobs.smartrecruiters.com/{token}/{jid}', ''
        offset+=len(items)
        if offset>=total: break
        if offset>=10000: raise ValueError('Pagination limit reached')
        time.sleep(.25)

def recruitee(token):
    items=get_json(f'https://{token}.recruitee.com/api/offers/')['offers']
    if not isinstance(items,list): raise ValueError('Invalid offers')
    for j in items:
        if j.get('kind')=='talent_pool': continue
        yield str(j['id']),j['title'],j.get('location') or ', '.join(str(j[k]) for k in ('city','state','country') if j.get(k)),j['careers_url'],text_html((j.get('description') or '')+' '+(j.get('requirements') or ''))

def workable(token):
    items=get_json(f'https://apply.workable.com/api/v1/widget/accounts/{token}?details=true')['jobs']
    if not isinstance(items,list): raise ValueError('Invalid jobs')
    for j in items:
        jid=str(j['shortcode']); loc=j.get('location') or ''
        if isinstance(loc,dict): loc=', '.join(str(loc[k]) for k in ('city','region','country') if loc.get(k))
        yield jid,j['title'],loc or ', '.join(str(j[k]) for k in ('city','state','country') if j.get(k)),j.get('url') or f'https://apply.workable.com/{token}/j/{jid}/',text_html(j.get('description'))

def workday(token):
    host,site=workday_parts(token); tenant=host.split('.')[0]; base=f'https://{host}/wday/cxs/{tenant}/{site}'; offset=0; seen=set()
    while True:
        data=get_json(base+'/jobs',{'appliedFacets':{},'limit':20,'offset':offset,'searchText':''}); items=data['jobPostings']; total=int(data['total'])
        if not isinstance(items,list) or (not items and offset<total): raise ValueError('Incomplete Workday page')
        for j in items:
            path=j['externalPath']
            if not path.startswith('/job/') or path in seen: raise ValueError('Invalid or repeated Workday posting')
            seen.add(path)
            yield path,j['title'],j.get('locationsText') or '',f'https://{host}/{site}{path}',''
        offset+=len(items)
        if offset>=total: break
        if offset>=10000: raise ValueError('Pagination limit reached')
        time.sleep(.25)

# Only inspect public HTTPS pages; no credentials, browser impersonation, or guessed slugs.
def public_url(url):
    p=urlparse(url)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443): raise ValueError('Not a public HTTPS URL')
    if not all(ipaddress.ip_address(x[4][0]).is_global for x in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)): raise ValueError('Non-public address')
    return url
class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        public_url(newurl); return super().redirect_request(req,fp,code,msg,headers,newurl)
def get_page(url):
    public_url(url)
    # Respect robots rules; unavailable robots is conservatively treated as failure except 404/410.
    from urllib.robotparser import RobotFileParser
    from urllib.error import HTTPError
    opener=build_opener(SafeRedirect()); p=urlparse(url); rp=RobotFileParser()
    try:
        with opener.open(Request(f'https://{p.netloc}/robots.txt',headers={'User-Agent':'PersonalJobMonitor/0.7'}),timeout=10) as r: rp.parse(r.read(250000).decode('utf-8','replace').splitlines())
    except HTTPError as e:
        if e.code not in (404,410): raise
        rp.parse([])
    if not rp.can_fetch('PersonalJobMonitor',url): raise ValueError('robots.txt disallows page')
    with opener.open(Request(url,headers={'User-Agent':'PersonalJobMonitor/0.7'}),timeout=15) as r:
        return r.geturl(),r.read(1500000).decode('utf-8','replace')
class Links(HTMLParser):
    def __init__(self): super().__init__(); self.urls=[]
    def handle_starttag(self,tag,attrs):
        for k,v in attrs:
            if k in ('href','src','data-src','data-url') and v: self.urls.append(v)
def discover(url,loader=None):
    direct=detect_url(url)
    if direct[0]!='manual': return direct[0],direct[1],url,'direct URL'
    loader=loader or get_page
    final,html=loader(url); p,t=detect_url(final)
    if p!='manual': return p,t,final,'redirect'
    parser=Links(); parser.feed(html); found={}
    for raw in parser.urls:
        u=urljoin(final,raw); p,t=detect_url(u)
        if p!='manual': found[(p,t)]=u
    if len(found)==1:
        (p,t),u=next(iter(found.items())); return p,t,u,'linked or embedded board'
    if len(found)>1: return 'manual','','','Ambiguous: multiple ATS boards'
    return 'manual','','','No supported board found'
