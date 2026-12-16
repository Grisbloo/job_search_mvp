import unittest, tempfile, threading
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import active_search, jobsearch, automation, intelligence
from discovery import unified
from integrations import setup
class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p=patch.object(jobsearch,'ROOT',Path(self.tmp.name)); p.start(); self.addCleanup(p.stop)
        active_search.save_config('id','key',['software developer','python developer'],'Texas',1,False)
        self.data={'results':[{'id':'1','title':'Junior Software Developer','company':{'display_name':'New Employer'},'location':{'display_name':'Dallas, TX'},'redirect_url':'https://www.adzuna.com/jobs/details/1','created':jobsearch.now(),'description':'Python'}]}
    def test_dedup_and_unknown(self):
        with closing(jobsearch.db()) as c:
            setup(c); out=active_search.search(c,loader=lambda *a:self.data); self.assertEqual(out['new_listings'],1); self.assertEqual(out['new_employers'],1)
            self.assertEqual(active_search.search(c,loader=lambda *a:self.data)['new_listings'],0)
            r=unified(c)[0]; self.assertEqual(r['availability'],'unknown'); self.assertFalse(r['eligible'])
    def test_failed_search_preserves_rows(self):
        with closing(jobsearch.db()) as c:
            active_search.search(c,loader=lambda *a:self.data)
            def fail(*a): raise RuntimeError('failed')
            self.assertEqual(len(active_search.search(c,loader=fail)['errors']),2); self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
    def test_cancel(self):
        with closing(jobsearch.db()) as c:
            self.assertEqual(active_search.search(c,cancel=lambda:True,loader=lambda *a:self.data)['new_listings'],0)
    def test_queue(self):
        worker=automation.AutomationWorker(); entered=threading.Event(); release=threading.Event(); calls=[]
        def run(task,**kw):
            calls.append(task); entered.set(); release.wait(3); return {}
        with patch('automation.run_task',side_effect=run):
            worker.start('scan'); self.assertTrue(entered.wait(2)); worker.start('search'); self.assertEqual(worker.pending(),['search']); release.set(); t=worker.thread
            if t: t.join(3)
            self.assertEqual(calls,['scan','search'])
