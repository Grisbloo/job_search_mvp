import unittest, sqlite3
from integrations import setup,relevant_mail,sync_mail,classify
class FakeCall:
    def __init__(self,data): self.data=data
    def execute(self): return self.data
class Fake:
    def users(self): return self
    def messages(self): return self
    def list(self,**kwargs): return FakeCall({'messages':[{'id':'same'}]})
    def get(self,**kwargs): return FakeCall({'payload':{'headers':[{'name':'From','value':'IBM <talent@ibm.com>'},{'name':'Subject','value':'Your IBM Application: Next Steps'}]},'snippet':'Your application'})
class UpgradeTests(unittest.TestCase):
    def setUp(self): self.c=sqlite3.connect(':memory:')
    def tearDown(self): self.c.close()
    def test_migration(self):
        self.c.execute('CREATE TABLE mail_events(message_id TEXT PRIMARY KEY,sender TEXT,subject TEXT,kind TEXT,received TEXT,reviewed INTEGER DEFAULT 0)')
        self.c.execute("INSERT INTO mail_events VALUES('old','sender','subject','review','date',0)")
        setup(self.c); setup(self.c)
        self.assertEqual(self.c.execute('SELECT account FROM mail_events').fetchone()[0],'legacy / unknown')
    def test_filter(self):
        self.assertFalse(relevant_mail('GitHub <notifications@github.com>','Interview process details',''))
        self.assertFalse(relevant_mail('ChatGPT <noreply@email.openai.com>','Business offer',''))
        self.assertTrue(relevant_mail('IBM <talent@ibm.com>','Your IBM Application: Next Steps','Your application'))
        self.assertEqual(classify('You have successfully submitted your IBM job application',''),'submitted')
    def test_mailbox_isolation(self):
        for account in ['one@example.com','two@example.com','one@example.com']: sync_mail(self.c,service=Fake(),account=account)
        self.assertEqual(self.c.execute('SELECT count(*) FROM mail_events').fetchone()[0],2)
        self.assertEqual(self.c.execute('SELECT count(*) FROM mail_seen').fetchone()[0],2)

    def test_duplicate_claim_during_fetch(self):
        c=self.c
        class RacingFake(Fake):
            def get(self,**kwargs):
                with c:
                    c.execute('INSERT INTO mail_seen VALUES(?,?)',('one@example.com','same'))
                return super().get(**kwargs)
        result=sync_mail(c,service=RacingFake(),account='one@example.com')
        self.assertEqual(result['new_relevant_messages'],0)
        self.assertEqual(c.execute('SELECT count(*) FROM mail_seen').fetchone()[0],1)
        self.assertEqual(c.execute('SELECT count(*) FROM mail_events').fetchone()[0],0)
    def test_duplicate_listing(self):
        class DuplicateFake(Fake):
            def list(self,**kwargs): return FakeCall({'messages':[{'id':'same'},{'id':'same'}]})
        result=sync_mail(self.c,service=DuplicateFake(),account='one@example.com')
        self.assertEqual(result['new_relevant_messages'],1)
        self.assertEqual(self.c.execute('SELECT count(*) FROM mail_seen').fetchone()[0],1)

class RateLimitTests(unittest.TestCase):
    def test_retries_quota_but_not_permission(self):
        from integrations import GmailRequests
        from types import SimpleNamespace
        class Failure(Exception): pass
        class Request:
            calls=0
            def execute(self):
                self.calls+=1
                if self.calls<3:
                    e=Failure('rateLimitExceeded'); e.resp=SimpleNamespace(status=403); raise e
                return 'ok'
        sleeps=[]; r=GmailRequests(interval=0,sleep=sleeps.append)
        req=Request(); self.assertEqual(r.execute(req),'ok'); self.assertEqual(req.calls,3)
        self.assertTrue(any(x>=2 for x in sleeps))
        class Denied:
            calls=0
            def execute(self):
                self.calls+=1; e=Failure('permission denied'); e.resp=SimpleNamespace(status=403); raise e
        req=Denied()
        with self.assertRaises(Failure): r.execute(req)
        self.assertEqual(req.calls,1)
    def test_resume_skips_seen_without_spending_fetch_limit(self):
        from integrations import GmailRequests
        class Paged(Fake):
            def list(self,**kwargs):
                return FakeCall({'messages':[{'id':'same'}],'nextPageToken':'next'} if not kwargs.get('pageToken') else {'messages':[{'id':'new'}]})
        c=sqlite3.connect(':memory:'); setup(c)
        c.execute("INSERT INTO mail_seen VALUES('a','same')"); c.commit()
        result=sync_mail(c,limit=1,service=Paged(),account='a',requests=GmailRequests(interval=0))
        self.assertEqual(result['new_messages_fetched'],1); self.assertEqual(result['messages_examined'],2)
        self.assertEqual(c.execute('SELECT count(*) FROM mail_seen').fetchone()[0],2); c.close()
