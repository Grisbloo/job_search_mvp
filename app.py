import streamlit as st
import tempfile, json, time
import active_search
import free_search
from sync_worker import SyncWorker
from automation import AutomationWorker, setup_automation, lock_status, recover_lock
import federal
import intelligence
import job_export
from contextlib import closing
from enrichment import setup_enrichment
from discovery import setup_discovery, workbook, import_rows, unified, scan_board
from jobsearch import ADAPTERS
from pathlib import Path
from jobsearch import db, ROOT, now
from integrations import (ingest_resume, sync_mail, sync_all, setup, accounts,
                          connect_account, migrate_legacy, disconnect_account, relevant_mail)
st.set_page_config(page_title='Job Search Automation',layout='wide')
st.title('Job Search Automation v0.12.2')
@st.cache_resource
def worker_resource(): return SyncWorker()
worker=worker_resource()
@st.cache_resource
def automation_resource(): return AutomationWorker()
auto=automation_resource()
c=db(); setup(c); setup_discovery(c); setup_automation(c); federal.setup_federal(c); setup_enrichment(c)
st.session_state.setdefault('nav_page','Dashboard')
st.sidebar.markdown('### Job Search')
for label,icon in [('Dashboard','📊'),('Job Discovery','🔎'),('Application Queue','☷'),('Correspondence','✉'),('Candidate Profile','♙'),('Automation','⏱'),('Settings','⚙')]:
    if st.sidebar.button(f'{icon}  {label}',key='nav_'+label,width="stretch",type='primary' if st.session_state.nav_page==label else 'secondary'):
        st.session_state.nav_page=label; st.rerun()
page=st.session_state.nav_page
st.markdown("""<style>[data-testid='stSidebar'] button {justify-content:flex-start;text-align:left;border-radius:8px;border:0;min-height:42px;} [data-testid='stSidebar'] button[kind='secondary'] {background:transparent;} [data-testid='stSidebar'] button:hover {background:rgba(128,128,128,.18);}</style>""",unsafe_allow_html=True)
st.session_state.setdefault('discovery_age',30)
st.session_state.setdefault('discovery_minimum',45)
st.session_state.setdefault('mail_days',365)
st.session_state.setdefault('mail_limit',2000)
st.session_state.setdefault('mail_refresh',False)
def rows(sql,args=()): return [dict(r) for r in c.execute(sql,args)]
def table(data):
    st.dataframe(data,width="stretch",column_config={'url':st.column_config.LinkColumn('Job link'), 'careers':st.column_config.LinkColumn('Career site')})
if page=='Job Discovery':
    st.subheader('Unified job discovery')
    st.markdown('Sources: [Jobicy](https://jobicy.com/), [Himalayas](https://himalayas.app/), [Remotive](https://remotive.com/), [Hacker News](https://news.ycombinator.com/), optional [Adzuna](https://www.adzuna.com/). Search leads require verification.')
    if st.button('Search Now',disabled=not active_search.configured() or worker.running()):
        auto.start('search'); st.session_state.nav_page='Automation'; st.rerun()
    if not active_search.configured(): st.info('Enable at least one search provider in Settings.')
    left,right=st.columns(2)
    age=left.number_input('Maximum evidence age (days)',1,365,value=st.session_state.discovery_age)
    minimum=right.slider('Minimum match score',1,100,value=st.session_state.discovery_minimum)
    st.session_state.discovery_age=age
    st.session_state.discovery_minimum=minimum
age=st.session_state.discovery_age
minimum=st.session_state.discovery_minimum
all_jobs=unified(c,age,minimum) if page in ('Dashboard','Job Discovery','Application Queue') else []
all_jobs=intelligence.assessments(c,all_jobs) if all_jobs else []
fields=['ai_score','ai_verdict','key','sources','company','title','location','url','score','reason','availability','freshness','email_date','imported','evidence_date','checked','previously_applied','status','eligible','closing_date','announcement','grade','pay']
def display(items): table([{k:r.get(k) for k in fields} for r in items])
if page=='Dashboard':
    a,b,d,e=st.columns(4)
    a.metric('Unique listings',len(all_jobs)); b.metric('Eligible for review',sum(r['eligible'] for r in all_jobs)); d.metric('Closed listings',sum(r['availability']=='closed' for r in all_jobs)); e.metric('Previously applied',sum(r['previously_applied'] for r in all_jobs))
    st.caption('Closed means absent from a successful supported board scan or manually confirmed closed. Old alerts are stale, not automatically closed.')
    st.write('Stale listings:',sum(r['freshness']=='stale' for r in all_jobs),'Unknown availability:',sum(r['availability']=='unknown' for r in all_jobs))
    st.subheader('Recent active-search activity')
    table(rows("SELECT started,finished,status,detail FROM automation_history WHERE task='search' ORDER BY id DESC LIMIT 10"))
    table(rows('SELECT * FROM mail_sync'))
if page=='Job Discovery':
    st.subheader('Export new jobs for external applications')
    export_days=st.number_input('Discovered within the last (days)',1,365,7)
    export_rows=job_export.new_jobs(all_jobs,export_days)
    if st.checkbox('Export eligible jobs only'): export_rows=[j for j in export_rows if j['eligible']]
    st.caption(f'{len(export_rows)} new, not previously applied listings. Unknown availability may require verification. Export does not change application status.')
    ex1,ex2=st.columns(2)
    ex1.download_button('Export CSV',job_export.csv_bytes(export_rows),'new_jobs.csv','text/csv')
    ex2.download_button('Export Excel',job_export.xlsx_bytes(export_rows),'new_jobs.xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    search=st.text_input('Search company, title or location').casefold()
    source=st.selectbox('Source',['All']+sorted({s for r in all_jobs for s in r['sources'].split(', ')}))
    state=st.selectbox('Availability',['All','open','closed','unknown'])
    fresh=st.selectbox('Freshness',['All','recent','stale','unknown'])
    only=st.checkbox('Eligible only')
    order=st.selectbox('Sort by',['score','company','title','location','evidence_date'])
    filtered=[r for r in all_jobs if search in ' '.join([r['company'],r['title'],r['location']]).casefold() and (source=='All' or source in r['sources'].split(', ')) and (state=='All' or state==r['availability']) and (fresh=='All' or fresh==r['freshness']) and (not only or r['eligible'])]
    display(sorted(filtered,key=lambda r:r.get(order) or (0 if order=='score' else ''),reverse=order in ('score','evidence_date')))
    if filtered:
        detail_options={r['key']:r for r in filtered}; detail_key=st.selectbox('Inspect job description',list(detail_options),format_func=lambda k:detail_options[k]['company']+' — '+detail_options[k]['title'])
        st.text_area('Retrieved job description / requirements',detail_options[detail_key].get('description') or 'No description retrieved yet.',height=250,disabled=True,key='desc_'+detail_key)
        if detail_options[detail_key].get('ai_result'):
            st.subheader('Local AI qualification assessment')
            st.write(detail_options[detail_key]['ai_result'])
    alerts=[r for r in filtered if r['origin'] in ('alert','search')]
    if alerts:
        choices={r['key']:r for r in alerts}; key=st.selectbox('Alert to verify',list(choices),format_func=lambda k:choices[k]['company']+' — '+choices[k]['title']+' ('+k+')')
        if choices[key]['url'].startswith('https://'): st.link_button('Open original listing',choices[key]['url'])
        availability=st.selectbox('Manually verified availability',['unknown','open','closed'])
        if st.button('Record availability check'):
            with c: c.execute("INSERT INTO discovery_review(key,availability,checked) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET availability=excluded.availability,checked=excluded.checked",(key,availability,now()))
            st.rerun()
    st.caption('Email dates are original message dates; imported is ingestion time. An alert must be manually verified open before queueing. Career listings use the last successful board scan.')
if page=='Application Queue':
    st.subheader('Unified application queue — human review required')
    st.caption(f'Using Job Discovery filters: minimum score {minimum}, maximum evidence age {age} days.')
    eligible=[r for r in all_jobs if r['eligible']]; display(sorted(eligible,key=lambda r:r['score'],reverse=True))
    if all_jobs:
        options={r['key']:r for r in all_jobs}; key=st.selectbox('Listing status',list(options),format_func=lambda k:options[k]['company']+' — '+options[k]['title']+' ('+k+')')
        status=st.selectbox('Verified status',['new','approved','submitted','rejected','interview','oa','skipped'])
        if st.button('Save verified status'):
            with c:
                if key.startswith('career:') and options[key]['origin']!='search': c.execute('UPDATE jobs SET status=? WHERE id=?',(status,int(key.split(':')[1])))
                else: c.execute("INSERT INTO discovery_review(key,status) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET status=excluded.status",(key,status))
            st.rerun()
    st.caption('Heuristic matching is not a full qualification check. No applications are sent automatically.')
if page=='Correspondence':
    st.caption('Read-only access. Review suggested classifications before updating application records.')
    days=st.number_input('Look back days',1,3650,value=st.session_state.mail_days)
    limit=st.number_input('Maximum messages per account',100,100000,value=st.session_state.mail_limit,step=100)
    refresh=st.checkbox('Reprocess existing LinkedIn / Indeed alerts (metadata backfill)',value=st.session_state.mail_refresh)
    st.session_state.mail_days=days
    st.session_state.mail_limit=limit
    st.session_state.mail_refresh=refresh
    st.caption('Backfill re-downloads job-board emails, including ones previously processed. Leave unchecked for normal incremental sync.')
    if st.button('Sync all Gmail accounts',disabled=not accounts() or worker.running() or auto.running()):
        worker.start(int(days),int(limit),refresh=refresh); st.rerun()
    @st.fragment(run_every=1)
    def sync_panel():
        state,result=worker.snapshot()
        if worker.running():
            st.write('Mailbox:',state.get('account','Connecting…'))
            total=state.get('total'); done=state.get('done',0)
            if state.get('phase')=='listing': st.info(f"Finding unprocessed messages — {state.get('scanned',0)} IDs examined")
            elif total is not None:
                st.progress(done/max(1,total),text=f'{done} / {total} messages processed')
                elapsed=state.get('elapsed',0)
                if done: st.caption(f'Estimated remaining for this mailbox: {max(0,elapsed/done*(total-done)):.0f} seconds')
                st.caption(f"Fetched: {state.get('fetched',0)} | Job links: {state.get('found',0)} | IDs examined: {state.get('scanned',0)}")
            if 'retry_seconds' in state: st.warning(f"Temporary API limit or server error. Retrying in {state['retry_seconds']:.1f}s")
            if st.button('Cancel synchronization'): worker.stop.set()
            if worker.stop.is_set(): st.caption('Cancellation requested; finishing current API request or transaction.')
        elif result is not None:
            st.json(result)
            if st.button('Refresh dashboard tables'): st.rerun()
    sync_panel()
    selected=st.selectbox('Mailbox',['All connected accounts','Legacy records']+accounts())
    events=rows('SELECT account,sender,subject,kind,received FROM mail_events ORDER BY received DESC')
    if selected=='All connected accounts': events=[r for r in events if r['account'] in accounts()]
    elif selected=='Legacy records': events=[r for r in events if r['account']=='legacy / unknown']
    else: events=[r for r in events if r['account']==selected]
    if not st.checkbox('Include unrelated legacy mail',value=False): events=[r for r in events if r['account']!='legacy / unknown' or relevant_mail(r['sender'],r['subject'],'') or r['kind']!='review']
    table(events)
if page=='Candidate Profile':
    active=ROOT/'private'/'active_resume.json'
    if active.exists():
        info=json.loads(active.read_text()); st.write('Active résumé:',info['filename']); st.write('Detected skills:',', '.join(info['detected_skills']))
        path=ROOT/Path(info['path'])
        if not path.exists(): path=ROOT/'private'/(info['sha256']+Path(info['filename']).suffix.lower())
        if path.exists(): st.download_button('Download active résumé',path.read_bytes(),file_name=info['filename'])
    f=st.file_uploader('Upload replacement résumé',type=['pdf','docx','txt','md'])
    if f and st.button('Activate résumé and rescore jobs'):
        try:
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/Path(f.name).name; p.write_bytes(f.getvalue()); ingest_resume(p,c)
            st.rerun()
        except Exception as e: st.error(str(e))
    st.caption('Skills are keyword matches; review for accuracy. Preferences remain in profile.json.')
if page=='Automation':
    st.subheader('Background discovery')
    st.caption('Runs continue while switching pages; closing the server stops its workers. Use the standalone scheduled command for unattended runs.')
    batch=st.number_input('Detection batch size',1,765,50)
    names=st.multiselect('Limit to selected employers (optional)',[r['name'] for r in rows('SELECT name FROM employers ORDER BY name')])
    x,y,z=st.columns(3)
    for col,task,label in [(x,'detect','Detect ATS boards'),(y,'scan','Scan career boards'),(z,'mail','Sync Gmail')]:
        if col.button(label,disabled=worker.running()):
            auto.start(task,batch=int(batch),selected=names or None); st.rerun()
    a,b=st.columns(2)
    if a.button('Search USAJobs',disabled=worker.running() or not federal.configured()):
        auto.start('federal'); st.rerun()
    if b.button('Enrich job descriptions',disabled=worker.running()):
        auto.start('enrich',batch=int(batch)); st.rerun()
    st.subheader('AI qualification queue')
    with closing(db()) as qc:
        candidates=[j for j in intelligence.assessments(qc,unified(qc)) if j['eligible'] and j.get('description','').strip()]
    saved=sum(bool(j['ai_result']) for j in candidates); failed=sum(j['ai_failed'] and not j['ai_result'] for j in candidates)
    st.write(f'{saved} assessed · {len(candidates)-saved-failed} pending · {failed} failed')
    for label,mode in [('Analyze next batch','next'),('Analyze all remaining jobs','all'),('Retry failed assessments','retry')]:
        if st.button(label,disabled=worker.running()):
            auto.start('analyze',batch=intelligence.config()['batch'],mode=mode); st.rerun()
    if st.button('Search new jobs',disabled=worker.running() or not active_search.configured()):
        auto.start('search'); st.rerun()
    @st.fragment(run_every=1)
    def automation_panel():
        state,result=auto.snapshot()
        if auto.running():
            st.info(f"{state.get('task','Starting')} — {state.get('phase','Processing')}")
            st.write(state.get('company') or state.get('account') or '')
            if state.get('title'): st.write(state['title'])
            if state.get('model'): st.caption('Model: '+state['model'])
            st.caption(f"Elapsed: {int(time.time()-state.get('started',time.time()))} seconds")
            if state.get('item_started'): st.caption(f"Current request elapsed: {int(time.time()-state['item_started'])} seconds (Ollama timeout: 240 seconds).")
            st.caption('Waiting tasks: '+(', '.join(auto.pending()) or 'None'))
            if state.get('total'): st.progress(min(1,state.get('done',0)/state['total']),text=f"{state.get('done',0)} / {state['total']}")
            if st.button('Cancel current operation and clear queue'): auto.cancel_all()
        elif result is not None:
            if isinstance(result,dict) and "analyzed" in result:
                st.metric("Assessments saved",result["analyzed"])
                st.metric("Errors",len(result["errors"]))
                if result["errors"]:
                    st.dataframe(result["errors"],width="stretch")
                    if st.button("Retry failed batch",disabled=worker.running()):
                        auto.start("analyze",batch=intelligence.config()["batch"],mode="retry"); st.rerun()
            else: st.write(result)
            if st.button('Refresh run history'): st.rerun()
    automation_panel()
    st.subheader('Automation recovery')
    try:
        status=lock_status(c)
        st.write('Lock status: '+status)
        confirmed=False
        if status=='legacy':
            confirmed=st.checkbox('I have stopped all older automation processes and confirmed none are running.')
            st.caption('Older locks do not contain process identity; recovery requires confirmation.')
        if st.button('Recover automation lock',disabled=auto.running() or worker.running() or not (status=='stale' or (status=='legacy' and confirmed))):
            recover_lock(c,legacy_confirmed=confirmed); st.success('Interrupted operation recovered.'); st.rerun()
    except Exception as exc: st.error(str(exc))
    st.subheader('Persistent run history'); table(rows('SELECT id,task,started,finished,status FROM automation_history ORDER BY id DESC LIMIT 100'))
    st.subheader('ATS detection history'); table(rows('SELECT * FROM ats_detection_history ORDER BY checked DESC'))
    st.subheader('Windows Task Scheduler'); st.code('python automation.py cycle',language='powershell')
    st.caption('Run every 30 minutes. Gmail and description enrichment are due every 30 minutes; detection, career scans and configured USAJobs searches every six hours. Avoid overlapping with manual Gmail sync.')
if page=='Settings':
    st.subheader('Active job search — free providers')
    st.caption('No API keys required for free feeds. Results are bounded and cached; free feeds primarily cover remote roles. Adzuna is optional.')
    ac=active_search.config()
    with st.form('active_search_config'):
        providers=st.multiselect('Free providers',list(free_search.PROVIDERS),default=ac['providers'])
        paid=st.checkbox('Enable optional paid Adzuna integration',ac['adzuna_enabled'])
        aid=st.text_input('Adzuna app ID (optional)',ac['app_id'])
        ak=st.text_input('Adzuna app key (blank retains existing)',type='password')
        aq=st.text_area('Saved job searches, one per line', '\n'.join(ac['queries']))
        al=st.text_input('Adzuna location (free feeds use source regions)',ac['location'])
        ap=st.number_input('Pages per query',1,5,ac['pages'])
        ae=st.checkbox('Enable scheduled active searches',ac['enabled'])
        if st.form_submit_button('Save active search settings'):
            try: active_search.save_config(aid,ak,aq.splitlines(),al,ap,ae,providers,paid); st.success('Saved')
            except Exception as exc: st.error(str(exc))
    st.subheader('Local AI (Ollama)')
    ai=intelligence.config()
    with st.form('ai_config'):
        model=st.text_input('Installed Ollama model',ai['model'])
        enabled=st.checkbox('Enable scheduled AI analysis',ai['enabled'])
        ai_batch=st.number_input('AI analysis batch size',1,100,ai['batch'])
        if st.form_submit_button('Save AI settings'):
            try: intelligence.save_config(model,enabled,ai_batch); st.success('Saved')
            except Exception as e: st.error(str(e))
    st.caption('Local endpoint: 127.0.0.1:11434. AI results are advisory, not verified eligibility or submission authorization.')
    st.subheader('USAJobs configuration')
    st.caption('Unofficial personal job search tool; not endorsed by OPM. Source: USAJobs. Request your own API key at developer.usajobs.gov/apirequest/.')
    cfg=federal.config()
    with st.form('federal_config'):
        fed_email=st.text_input('USAJobs API registration email',cfg['email'])
        fed_key=st.text_input('USAJobs API key (leave blank to retain existing key)',type='password')
        fed_queries=st.text_area('Search terms, one per line', '\n'.join(cfg['queries']))
        fed_location=st.text_input('Location (blank = nationwide)',cfg['location'])
        fed_pages=st.number_input('Maximum pages per search',1,20,int(cfg['pages']))
        if st.form_submit_button('Save USAJobs configuration'):
            try: federal.save_config(fed_email,fed_key,fed_queries.splitlines(),fed_location,fed_pages); st.success('Configuration saved locally.')
            except Exception as exc: st.error(str(exc))
    st.subheader('Workbook imports')
    for kind,label in [('employers','Employer audit'),('history','Application history')]:
        f=st.file_uploader(label,type=['xlsx','csv'],key=kind)
        if f:
            try:
                sheets=workbook(f.getvalue(),f.name); sheet=st.selectbox('Worksheet',list(sheets),key=kind+'_sheet')
                st.write('First rows:',sheets[sheet][:4])
                if st.button('Import '+label,key=kind+'_import'):
                    n,skipped=import_rows(c,sheets[sheet],kind); st.success(f'{n} rows imported/updated; {skipped} skipped.')
            except Exception as exc: st.error(str(exc))
    employers=rows('SELECT e.*,d.description FROM employers e LEFT JOIN employer_details d USING(name) ORDER BY name')
    supported=[e for e in employers if e['source'] in ADAPTERS]
    st.write(f'{len(employers)} employers; {len(supported)} supported board configurations.')
    providers=list(ADAPTERS)+['manual']
    for start in range(0,len(providers),4):
        cols=st.columns(4)
        for col,provider in zip(cols,providers[start:start+4]):
            col.metric(provider.title() if provider!='manual' else 'Needs configuration',sum(x['source']==provider for x in employers))
    st.caption('Automatic detection and background scans are now on the Automation page.')
    if employers and not supported:
        st.warning('No supported boards. Re-import the master Audit worksheet to recover Best link and Company profile fields.')
    employer_search=st.text_input('Find employer').casefold()
    employer_source=st.selectbox('Employer source',['All']+sorted({x['source'] for x in employers}))
    table([x for x in employers if employer_search in x['name'].casefold() and (employer_source=='All' or x['source']==employer_source)])
    st.subheader('Configure career board')
    if employers:
        from discovery import board
        by_name={x['name']:x for x in employers}
        employer_name=st.selectbox('Employer to configure',list(by_name))
        existing=by_name[employer_name]
        new_url=st.text_input('Direct ATS board URL',value=existing['careers'] or '',key='board_url_'+employer_name)
        provider,token=board(new_url)
        st.caption(f'Detected provider: {provider}; board token: {token or "unknown"}')
        if st.button('Save board configuration',disabled=provider=='manual' or worker.running() or auto.running()):
            with c:
                c.execute('UPDATE employers SET source=?, token=?, careers=? WHERE name=?',(provider,token,new_url,employer_name))
            st.rerun()
    st.caption('Unsupported career URLs are retained for manual review; no guessed board tokens.')
    st.subheader('Gmail accounts')
    st.caption('One OAuth client, separate tokens. Authentication opens a local browser. Credentials never need to be uploaded here.')
    if (ROOT/'private'/'gmail_token.json').exists():
        if st.button('Import existing v0.2 Gmail authorization',disabled=worker.running() or auto.running()):
            try: st.success('Imported '+migrate_legacy())
            except Exception as e: st.error(str(e))
    address=st.text_input('Gmail address')
    if st.button('Connect or reconnect account',disabled=worker.running() or auto.running()):
        try:
            if not address.strip() or '@' not in address: raise ValueError('Enter the Gmail address first.')
            st.success('Connected '+connect_account(address))
        except Exception as e: st.error(str(e))
    for account in accounts():
        x,y,z=st.columns([4,1,1]); x.write(account)
        if y.button('Sync',key='sync_'+account,disabled=worker.running() or auto.running()):
            worker.start(int(st.session_state.mail_days),int(st.session_state.mail_limit),account=account,refresh=st.session_state.mail_refresh); st.rerun()
        if z.button('Disconnect locally',key='disconnect_'+account,disabled=worker.running() or auto.running()): disconnect_account(account); st.rerun()
    st.caption('Disconnect removes the local token only. Revoke Google access separately if desired. Historical records are retained.')
    st.subheader('Scheduled operation'); st.code('python jobsearch.py mail-sync --days 30 --limit 2000',language='powershell')
    st.caption('Use Windows Task Scheduler after both accounts work. Do not run multiple syncs concurrently.')
c.close()
