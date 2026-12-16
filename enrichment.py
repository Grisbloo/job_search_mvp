"""Bounded job detail retrieval for supported public endpoints."""
import re,time
from urllib.parse import quote
from jobsearch import plain,now,rank
from integrations import current_profile
from ats_extra import get_json,workday_parts,valid_token

def setup_enrichment(c):
    c.execute('CREATE TABLE IF NOT EXISTS detail_history(job_id INTEGER PRIMARY KEY, checked TEXT, result TEXT)'); c.commit()

def detail(source,token,jid,loader=None):
    loader=loader or get_json
    if not valid_token(source,token): raise ValueError('Invalid board token')
    if source=='workday':
        host,site=workday_parts(token); tenant=host.split('.')[0]
        if not re.fullmatch(r'/job/[A-Za-z0-9_./%~-]+',jid) or any(s in ('.','..') for s in jid.split('/')) or '%' in jid and re.search(r'%2[eEfF]|%5[cC]',jid): raise ValueError('Invalid job path')
        data=loader(f'https://{host}/wday/cxs/{tenant}/{site}{jid}'); return plain(data['jobPostingInfo']['jobDescription'])
    if source=='smartrecruiters':
        if not re.fullmatch(r'[A-Za-z0-9_-]+',jid): raise ValueError('Invalid posting ID')
        data=loader(f'https://api.smartrecruiters.com/v1/companies/{token}/postings/{jid}'); sections=data['jobAd']['sections']; return '\n\n'.join(str(s.get('title') or k)+': '+plain(s.get('text')) for k,s in sections.items() if isinstance(s,dict) and s.get('text'))
    raise ValueError('Unsupported detail source')

def enrich(c,batch=50,cancel=lambda:False,progress=lambda x:None,loader=None):
    setup_enrichment(c); profile=current_profile()
    jobs=list(c.execute('''SELECT j.*, e.token FROM jobs j JOIN employers e ON e.name=j.company AND e.source=j.source LEFT JOIN detail_history h ON j.id=h.job_id WHERE j.active=1 AND j.source IN ('workday','smartrecruiters') AND (h.checked IS NULL OR julianday(h.checked)<julianday('now','-7 days') OR (h.result='ok' AND julianday(h.checked)<julianday('now','-1 day'))) ORDER BY CASE WHEN h.checked IS NULL THEN 0 ELSE 1 END,j.score DESC,j.id LIMIT ?''',(max(1,min(int(batch),1000)),)))
    done=0; errors=[]
    for i,j in enumerate(jobs):
        if cancel(): break
        progress(dict(task='enrich',company=j['company'],done=i,total=len(jobs)))
        try:
            desc=detail(j['source'],j['token'],j['external_id'],loader)
            if not desc.strip(): raise ValueError('Empty description')
            score,reason=rank(j['title'],j['location'],desc,profile)
            with c:
                c.execute('UPDATE jobs SET description=?,score=?,reason=? WHERE id=?',(desc,score,reason,j['id'])); c.execute('INSERT OR REPLACE INTO detail_history VALUES(?,?,?)',(j['id'],now(),'ok'))
            done+=1
        except Exception as exc:
            with c: c.execute('INSERT OR REPLACE INTO detail_history VALUES(?,?,?)',(j['id'],now(),'error: '+type(exc).__name__))
            errors.append({'job_id':j['id'],'error':type(exc).__name__})
        progress(dict(task='enrich',company=j['company'],done=i+1,total=len(jobs)))
        if loader is None: time.sleep(.5)
    return {'enriched':done,'errors':errors,'selected':len(jobs)}
