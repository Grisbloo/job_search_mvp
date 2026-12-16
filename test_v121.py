import unittest, tempfile, os
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
import psutil, automation, intelligence, jobsearch
class HotfixTests(unittest.TestCase):
    def test_recovery(self):
        with tempfile.TemporaryDirectory() as d, patch.object(jobsearch,'ROOT',Path(d)), closing(jobsearch.db()) as c:
            automation.setup_automation(c)
            with c:
                c.execute("INSERT INTO automation_lease VALUES(1,'a',0)")
                c.execute("INSERT INTO automation_owner VALUES('a',?,?)",(os.getpid(),psutil.Process().create_time()))
            self.assertEqual(automation.lock_status(c),'live')
            with self.assertRaises(RuntimeError): automation.recover_lock(c)
            with c: c.execute('UPDATE automation_owner SET created=0')
            self.assertEqual(automation.recover_lock(c),'stale')
            self.assertEqual(automation.lock_status(c),'free')
    def test_legacy(self):
        with tempfile.TemporaryDirectory() as d, patch.object(jobsearch,'ROOT',Path(d)), closing(jobsearch.db()) as c:
            automation.setup_automation(c)
            with c: c.execute("INSERT INTO automation_lease VALUES(1,'a',0)")
            with self.assertRaises(RuntimeError): automation.recover_lock(c)
            self.assertEqual(automation.recover_lock(c,True),'legacy')
    def test_retry_and_chunks(self):
        seen=[]
        def loader(model,cv,job):
            seen.append(job['description'])
            if len(seen)==1: return {}
            return dict(score=80,verdict='match',summary='ok',requirements=[dict(requirement='Python',type='mandatory',status='supported',evidence='Python')])
        desc='a'*12000+'b'*12000+'c'
        result=intelligence.evaluate('model',{'text':'Python'},{'description':desc},loader,lambda:False,lambda x:None)
        self.assertEqual(result['verdict'],'review'); self.assertEqual(''.join(seen[1:]),desc)
    def test_bounded_retry(self):
        calls=[]
        def loader(*args): calls.append(1); return {}
        with self.assertRaises(ValueError): intelligence.evaluate('m',{'text':'x'},{'description':'x'},loader,lambda:False,lambda x:None)
        self.assertEqual(len(calls),3)
