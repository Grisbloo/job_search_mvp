import unittest,tempfile
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from datetime import datetime,timezone
import jobsearch, federal, enrichment, discovery, integrations
class FederalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=patch.object(jobsearch,'ROOT',Path(self.tmp.name)); self.p.start(); self.c=jobsearch.db(); integrations.setup(self.c)
    def tearDown(self): self.c.close(); self.p.stop(); self.tmp.cleanup()
    def item(self, id='123',close='2099-01-01T23:59:00-05:00'):
        return {'MatchedObjectId':id,'MatchedObjectDescriptor':{'PositionTitle':'Computer Scientist','PositionURI':'https://www.usajobs.gov/job/'+id,'OrganizationName':'Air Force','PositionLocationDisplay':'Texas','QualificationSummary':'Python and SQL','ApplicationCloseDate':close,'UserArea':{'Details':{'MajorDuties':['Write software'],'Education':'Bachelor degree'}}}}
    def search(self,items):
        with patch('federal.config',return_value={'email':'test@example.com','key':'dummy','queries':['Computer Scientist'],'location':'','pages':1}): return federal.search(self.c,loader=lambda u,h:{'SearchResult':{'SearchResultItems':items,'SearchResultCountAll':len(items)}})
    def test_import_and_no_close_on_absence(self):
        self.assertEqual(self.search([self.item()])['jobs'],1); self.search([]); self.assertEqual(self.c.execute('SELECT active FROM jobs').fetchone()[0],1)
    def test_expired(self):
        self.search([self.item(close='2000-01-01T23:59:00-05:00')]); self.assertEqual(self.c.execute('SELECT active FROM jobs').fetchone()[0],0)
    def test_details(self):
        self.search([self.item()]); r=self.c.execute('SELECT description FROM jobs').fetchone()[0]; self.assertIn('Python',r); self.assertIn('Bachelor',r)
    def test_duplicate(self):
        self.search([self.item()]); self.search([self.item()]); self.assertEqual(self.c.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
    def test_enrichment_workday(self):
        self.assertIn('Python',enrichment.detail('workday','abc.wd1.myworkdayjobs.com:Careers','/job/Texas/Engineer_R1',lambda u:{'jobPostingInfo':{'jobDescription':'<p>Python</p>'}}))
    def test_enrichment_smart(self):
        self.assertIn('SQL',enrichment.detail('smartrecruiters','ABC','123',lambda u:{'jobAd':{'sections':{'qualifications':{'text':'SQL'}}}}))
    def test_enrichment_preserved(self):
        self.c.execute("INSERT INTO employers VALUES('A','smartrecruiters','ABC','')"); self.c.commit(); e=dict(self.c.execute('SELECT * FROM employers').fetchone()); a=lambda t:[('123','Software Engineer','Texas','https://example.com/job','')]; discovery.scan_board(self.c,e,a); result=enrichment.enrich(self.c,loader=lambda u:{'jobAd':{'sections':{'qualifications':{'text':'Python SQL'}}}}); self.assertEqual(result['enriched'],1); discovery.scan_board(self.c,e,a); self.assertIn('Python',self.c.execute('SELECT description FROM jobs').fetchone()[0])
    def test_unsafe_link(self):
        item=self.item(); item['MatchedObjectDescriptor']['PositionURI']='https://example.com/job'; self.assertRaises(ValueError,federal.parse_item,item)
