"""Thread-backed sync, polled by Streamlit; no Streamlit calls in worker."""
import threading
from jobsearch import db
from integrations import sync_all,sync_mail
class SyncWorker:
    def __init__(self):
        self.lock=threading.Lock(); self.stop=threading.Event(); self.thread=None; self.state={}; self.result=None
    def running(self): return self.thread is not None and self.thread.is_alive()
    def start(self,days,limit,account=None,refresh=False):
        with self.lock:
            if self.running(): return False
            self.stop.clear(); self.state={'phase':'starting'}; self.result=None
            def update(state):
                with self.lock: self.state=state.copy()
            def run():
                c=None
                try:
                    c=db(); kwargs=dict(progress=update,cancel=self.stop.is_set,refresh_alerts=refresh)
                    result={account:sync_mail(c,days,limit,account=account,**kwargs)} if account else sync_all(c,days,limit,**kwargs)
                except Exception as e: result={'error':str(e)}
                finally:
                    if c is not None: c.close()
                with self.lock: self.result=result
            self.thread=threading.Thread(target=run,daemon=True); self.thread.start(); return True
    def snapshot(self):
        with self.lock: return self.state.copy(),self.result
