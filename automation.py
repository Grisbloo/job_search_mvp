"""Persistent discovery automation. Never submits applications."""
from contextlib import closing
import argparse, json, time, threading, sqlite3, os
from datetime import datetime, timezone, timedelta
from jobsearch import db, now, ADAPTERS
from discovery import scan_board, detect_employer, setup_discovery
from integrations import setup, sync_all
from federal import search as federal_search, configured as federal_configured
from enrichment import enrich
import intelligence
import active_search

def setup_automation(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS automation_history(id INTEGER PRIMARY KEY, task TEXT NOT NULL, started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL, detail TEXT);
    CREATE TABLE IF NOT EXISTS ats_detection_history(name TEXT PRIMARY KEY, checked TEXT NOT NULL, result TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS automation_lease(id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT, heartbeat REAL);''')
    c.execute("CREATE TABLE IF NOT EXISTS automation_owner(owner TEXT PRIMARY KEY, pid INTEGER, created REAL)")
    c.commit()

def lock_status(c):
    import psutil
    row=c.execute("SELECT l.owner,o.pid,o.created FROM automation_lease l LEFT JOIN automation_owner o ON l.owner=o.owner").fetchone()
    if not row: return "free"
    if row[1] is None: return "legacy"
    try:
        proc=psutil.Process(row[1])
        return "live" if abs(proc.create_time()-row[2])<0.01 else "stale"
    except psutil.NoSuchProcess: return "stale"
    except (psutil.Error,OSError): return "unknown"

def recover_lock(c, legacy_confirmed=False):
    setup_automation(c)
    c.execute("BEGIN IMMEDIATE")
    try:
        status=lock_status(c)
        if status not in ("free","stale") and not (status=="legacy" and legacy_confirmed):
            raise RuntimeError("Recovery blocked: "+status+" lock")
        c.execute("UPDATE automation_history SET status='interrupted',finished=? WHERE status='running'",(now(),))
        c.execute("DELETE FROM automation_lease")
        c.execute("DELETE FROM automation_owner")
        c.commit()
        return status
    except BaseException:
        c.rollback(); raise

def run_task(task, cancel=lambda:False, progress=lambda x:None, batch=50, days=30, limit=2000, selected=None, mode='next'):
    import uuid
    c=db(); owner=uuid.uuid4().hex; rid=None
    try:
        setup(c); setup_discovery(c); setup_automation(c)
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM automation_lease').fetchone():
            c.rollback(); raise RuntimeError('Another automation run holds the lock. Check for a running process before clearing a stale lock.')
        import psutil
        c.execute('INSERT INTO automation_lease VALUES(1,?,?)',(owner,time.time()))
        c.execute("INSERT INTO automation_owner VALUES(?,?,?)",(owner,os.getpid(),psutil.Process().create_time()))
        rid=c.execute('INSERT INTO automation_history(task,started,status) VALUES(?,?,?)',(task,now(),'running')).lastrowid; c.commit()
        results=[]
        if task=='mail':
            results=sync_all(c,days,limit,progress=progress,cancel=cancel)
            failed=any('error' in v for v in results.values())
        elif task=='federal':
            results=federal_search(c,cancel=cancel,progress=progress); failed=bool(results['errors'] or results['truncated_queries'])
        elif task=='search':
            results=active_search.search(c,cancel=cancel,progress=progress); failed=bool(results['errors'])
        elif task=='analyze':
            results=intelligence.analyze(c,batch=batch,cancel=cancel,progress=progress,mode=mode); failed=bool(results['errors'])
        elif task=='enrich':
            results=enrich(c,batch=batch,cancel=cancel,progress=progress); failed=bool(results['errors'])
        else:
            employers=[dict(r) for r in c.execute('SELECT * FROM employers ORDER BY name')]
            if task=='detect':
                cutoff=(datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
                recent={r[0] for r in c.execute('SELECT name FROM ats_detection_history WHERE checked>?',(cutoff,))}
                employers=[e for e in employers if e['source']=='manual' and e['careers'] and (selected is not None or e['name'] not in recent)]
            elif task=='scan': employers=[e for e in employers if e['source'] in ADAPTERS]
            else: raise ValueError('Unknown task')
            if selected is not None: employers=[e for e in employers if e['name'] in selected]
            if task=='detect': employers=employers[:batch]
            failed=False
            for i,e in enumerate(employers):
                if cancel(): break
                progress(dict(task=task,done=i,total=len(employers),company=e['name']))
                try:
                    if task=='detect':
                        provider,token,note=detect_employer(c,e); result=f'{provider}: {note}'
                    else: result=f'{scan_board(c,e)} jobs'
                except Exception as exc:
                    result=f'ERROR: {exc}'; failed=True
                with c:
                    if task=='detect': c.execute('INSERT INTO ats_detection_history VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET checked=excluded.checked,result=excluded.result',(e['name'],now(),result))
                    c.execute('UPDATE automation_lease SET heartbeat=? WHERE owner=?',(time.time(),owner))
                results.append({'company':e['name'],'result':result})
                progress(dict(task=task,done=i+1,total=len(employers),company=e['name']))
                for _ in range(10):
                    if cancel(): break
                    time.sleep(.1)
        status='cancelled' if cancel() else ('partial' if failed else 'complete')
        with c: c.execute('UPDATE automation_history SET finished=?,status=?,detail=? WHERE id=?',(now(),status,json.dumps(results),rid))
        return results
    except Exception as exc:
        if rid is not None:
            c.rollback()
            with c: c.execute('UPDATE automation_history SET finished=?,status=?,detail=? WHERE id=?',(now(),'failed',str(exc),rid))
        raise
    finally:
        try:
            if rid is not None:
                with c:
                    c.execute('DELETE FROM automation_lease WHERE owner=?',(owner,))
                    c.execute('DELETE FROM automation_owner WHERE owner=?',(owner,))
        finally:
            c.close()

class AutomationWorker:
    def __init__(self):
        self.stop=threading.Event(); self.thread=None; self.lock=threading.Lock(); self.state={}; self.result=None; self.queue=[]
    def running(self): return self.thread is not None and self.thread.is_alive()
    def pending(self):
        with self.lock: return [t for t,k in self.queue]
    def cancel_all(self):
        with self.lock: self.queue.clear(); self.stop.set()
    def start(self,task,**kwargs):
        with self.lock:
            if any(t==task for t,k in self.queue) or (self.running() and self.state.get('task')==task): return False
            self.queue.append((task,kwargs))
            if self.running(): return True
            self.stop.clear(); self.result=None
            def update(s):
                with self.lock:
                    self.state={**self.state,**s}
                    if 'item_started' not in s: self.state.pop('item_started',None)
            def work():
                while True:
                    with self.lock:
                        if self.stop.is_set() or not self.queue:
                            self.thread=None; return
                        task,kwargs=self.queue.pop(0); self.state={'task':task,'phase':'Starting','started':time.time()}
                    try: result=run_task(task,cancel=self.stop.is_set,progress=update,**kwargs)
                    except Exception as exc: result={'error':str(exc)}
                    with self.lock: self.result=result
            self.thread=threading.Thread(target=work,daemon=True); self.thread.start(); return True
    def snapshot(self):
        with self.lock: return self.state.copy(),self.result

def due(c,task,hours):
    row=c.execute('SELECT started FROM automation_history WHERE task=? ORDER BY id DESC LIMIT 1',(task,)).fetchone()
    return not row or datetime.fromisoformat(row[0])+timedelta(hours=hours)<=datetime.now(timezone.utc)

def main():
    p=argparse.ArgumentParser(); p.add_argument('task',choices=['detect','scan','mail','federal','enrich','analyze','search','cycle','recover-lock']); p.add_argument('--batch',type=int,default=50); p.add_argument('--days',type=int,default=30); p.add_argument('--limit',type=int,default=2000); a=p.parse_args()
    if a.task=='recover-lock':
        with closing(db()) as c: recover_lock(c)
        print('Recovery complete.'); return
    tasks=(['mail','detect','scan']+(['federal'] if federal_configured() else [])+(['search'] if active_search.configured() and active_search.config()['enabled'] else [])+['enrich']+(['analyze'] if intelligence.config()['enabled'] else [])) if a.task=='cycle' else [a.task]
    for task in tasks:
        with closing(db()) as c, c:
            setup_automation(c); needed=a.task!='cycle' or due(c,task,{'mail':.5,'detect':6,'scan':6,'federal':6,'enrich':.5,'analyze':.5,'search':6}[task])
        if needed: print(json.dumps(run_task(task,batch=intelligence.config()['batch'] if task=='analyze' and a.task=='cycle' else a.batch,days=a.days,limit=a.limit),indent=2))
if __name__=='__main__': main()
