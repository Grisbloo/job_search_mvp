import unittest,sqlite3,io
from unittest.mock import patch
from datetime import datetime,timezone,timedelta
from email.utils import format_datetime
from jobsearch import db,now
from integrations import setup
from discovery import *
class Discovery(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:'); self.c.row_factory=sqlite3.Row
        self.c.executescript('''CREATE TABLE employers(name TEXT PRIMARY KEY,source TEXT,token TEXT,careers TEXT); CREATE TABLE jobs(id INTEGER PRIMARY KEY,company TEXT,source TEXT,external_id TEXT,title TEXT,location TEXT,url TEXT,description TEXT,score INTEGER,reason TEXT,status TEXT DEFAULT 'new',first_seen TEXT,last_seen TEXT,active INTEGER DEFAULT 1,UNIQUE(company,source,external_id)); CREATE TABLE runs(id INTEGER PRIMARY KEY,company TEXT,time TEXT,result TEXT);'''); setup(self.c); setup_discovery(self.c)
    def tearDown(self): self.c.close()
    def alert(self, age=1,title='Junior Software Developer'):
        c=self.c; c.execute('INSERT INTO alert_jobs(source,external_id,url,title,message_id,seen,company,location) VALUES(?,?,?,?,?,?,?,?)',('linkedin','1','https://www.linkedin.com/jobs/view/1/',title,'a:m',now(),'Example Inc','Dallas, TX')); c.execute('INSERT INTO alert_origins VALUES(?,?,?,?)',('linkedin','1','a','m')); c.execute('INSERT INTO mail_events(message_id,received) VALUES(?,?)',('a:m',format_datetime(datetime.now(timezone.utc)-timedelta(days=age)))); c.commit()
    def verify(self): self.c.execute('INSERT INTO discovery_review(key,availability,checked) VALUES(?,?,?)',('alert:linkedin:1','open',now())); self.c.commit()
    def test_import(self):
        r=[['Company','Career Site','Company Description'],['Example','https://jobs.lever.co/example','Test'],['Other','https://example.com/jobs','Other']]; self.assertEqual(import_rows(self.c,r,'employers'),(2,0)); import_rows(self.c,r,'employers'); self.assertEqual(self.c.execute('SELECT count(*) FROM employers').fetchone()[0],2); self.assertEqual(self.c.execute("SELECT token FROM employers WHERE name='Example'").fetchone()[0],'example')
    def test_xlsx_hyperlink(self):
        from openpyxl import Workbook
        w=Workbook(); w.active.append(['Company','Career Site']); w.active.append(['Example','Click']); w.active['B2'].hyperlink='https://jobs.lever.co/example'; b=io.BytesIO(); w.save(b); self.assertEqual(workbook(b.getvalue(),'a.xlsx')['Sheet'][1][1],'https://jobs.lever.co/example')
    def test_unknown(self): self.alert(); self.assertFalse(unified(self.c)[0]['eligible'])
    def test_verified(self): self.alert(); self.verify(); self.assertTrue(unified(self.c)[0]['eligible'])
    def test_stale(self): self.alert(200); self.verify(); r=unified(self.c)[0]; self.assertEqual(r['freshness'],'stale'); self.assertFalse(r['eligible']); self.assertNotEqual(r['email_date'],r['imported'])
    def test_history(self):
        self.alert(); self.verify(); import_rows(self.c,[['Company','Role','Date Applied','Result'],['Example','Junior Software Developer','2026-11-02','Rejected']],'history'); r=unified(self.c)[0]; self.assertTrue(r['previously_applied']); self.assertFalse(r['eligible'])
    def test_internship(self): self.alert(title='Software Developer Internship'); self.verify(); self.assertEqual(unified(self.c)[0]['score'],0)
    def test_scan_failure_and_close(self):
        e={'name':'Example','source':'lever','token':'example'}; scan_board(self.c,e,lambda t:[('1','Junior Software Developer','Dallas, TX','https://jobs.lever.co/example/1','Python')]); self.assertTrue(unified(self.c)[0]['eligible']);
        def fail(t): raise RuntimeError('network')
        with self.assertRaises(RuntimeError): scan_board(self.c,e,fail)
        self.assertEqual(unified(self.c)[0]['availability'],'open'); scan_board(self.c,e,lambda t:[]); self.assertEqual(unified(self.c)[0]['availability'],'closed')
    def test_cross_source(self):
        self.alert(); scan_board(self.c,{'name':'Example','source':'lever','token':'example'},lambda t:[('1','Junior Software Developer','Dallas, TX','https://jobs.lever.co/example/1','Python')]); self.assertEqual(len(unified(self.c)),1); self.assertIn('linkedin',unified(self.c)[0]['sources'])
if __name__=='__main__': unittest.main()
