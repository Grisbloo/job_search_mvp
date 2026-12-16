import unittest, sqlite3, base64
from alert_parser import parse_alerts, canonical_job
from integrations import sync_mail, setup, GmailRequests
from test_v03 import Fake, FakeCall
class AlertTests(unittest.TestCase):
    def test_linkedin(self):
        html='<a href="https://www.linkedin.com/jobs/view/123/">Junior Developer</a><div>Acme · Dallas, TX</div>'
        self.assertEqual(parse_alerts(html)[0][3:],('Junior Developer','Acme','Dallas, TX'))
    def test_indeed(self):
        html='<a href="https://www.indeed.com/rc/clk?jk=abc123&amp;from=email">Python Developer</a><div>Acme</div><div>Dallas, TX</div>'
        self.assertEqual(parse_alerts(html)[0][3:],('Python Developer','Acme','Dallas, TX'))
    def test_unknown_link(self):
        self.assertIsNone(canonical_job('https://indeed.com.evil.test/viewjob?jk=abc'))
        self.assertEqual(parse_alerts('<a href="https://www.indeed.com/viewjob?jk=abc">Apply now</a>')[0][3:],('Unverified job alert','',''))
    def test_encoded_redirect(self):
        self.assertEqual(canonical_job('https://www.indeed.com/r?url=https%3A%2F%2Fwww.indeed.com%2Fviewjob%3Fjk%3Dabc')[1],'abc')
    def test_cancel_resume_and_backfill(self):
        class Mail(Fake):
            def list(self,**kwargs): return FakeCall({'messages':[{'id':'one'},{'id':'two'}]})
            def get(self,**kwargs):
                html='<a href="https://www.linkedin.com/jobs/view/123/">Software Engineer</a><div>Acme · Dallas, TX</div>'
                return FakeCall({'payload':{'mimeType':'text/html','body':{'data':base64.urlsafe_b64encode(html.encode()).decode()},'headers':[{'name':'From','value':'jobs@linkedin.com'}]}})
        c=sqlite3.connect(':memory:'); states=[]
        opts=dict(service=Mail(),account='a',requests=GmailRequests(interval=0),progress=states.append)
        r=sync_mail(c,**opts,cancel=lambda: any(s.get('done')==1 for s in states)); self.assertTrue(r['cancelled']); self.assertEqual(c.execute('SELECT count(*) FROM mail_seen').fetchone()[0],1)
        r=sync_mail(c,**opts); self.assertEqual(r['new_messages_fetched'],1)
        c.execute("UPDATE alert_jobs SET title='Unverified job alert',company='',location=''"); c.commit()
        sync_mail(c,**opts,refresh_alerts=True); self.assertEqual(c.execute('SELECT title,company,location FROM alert_jobs').fetchone(),('Software Engineer','Acme','Dallas, TX')); c.close()
if __name__=='__main__': unittest.main()
