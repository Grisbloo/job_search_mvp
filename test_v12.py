import unittest,tempfile
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import jobsearch,active_search,free_search
from integrations import setup
from discovery import unified
class FreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p=patch.object(jobsearch,'ROOT',Path(self.tmp.name)); p.start(); self.addCleanup(p.stop)
        self.cfg=active_search.config(); self.cfg.update(queries=['software engineer'],providers=['jobicy','remotive'])
        self.row=dict(id=12,jobTitle='Software Engineer',companyName='New Company',jobGeo='USA',url='https://jobicy.com/jobs/12',jobDescription='<p>Python</p>',pubDate=jobsearch.now())
    def test_no_credentials(self):
        self.assertTrue(active_search.configured()); self.assertFalse(active_search.config()['adzuna_enabled'])
    def test_duplicate_and_unverified(self):
        with closing(jobsearch.db()) as c:
            setup(c); active_search.setup(c)
            loader=lambda provider,cfg: [self.row,self.row] if provider=='jobicy' else []
            out=free_search.search(c,self.cfg,loader=loader); self.assertEqual(out['new_listings'],1); self.assertEqual(out['new_employers'],1)
            self.assertEqual(free_search.search(c,self.cfg,loader=loader)['new_listings'],0)
            row=unified(c)[0]; self.assertEqual(row['availability'],'unknown'); self.assertFalse(row['eligible'])
    def test_failure_isolated(self):
        def loader(provider,cfg):
            if provider=='remotive': raise RuntimeError('offline')
            return [self.row]
        with closing(jobsearch.db()) as c:
            active_search.setup(c); out=free_search.search(c,self.cfg,loader=loader)
            self.assertEqual(out['new_listings'],1); self.assertEqual(len(out['errors']),1)
    def test_cache(self):
        with closing(jobsearch.db()) as c:
            active_search.setup(c); self.cfg['providers']=['jobicy']
            with patch('free_search.fetch',return_value=[self.row]) as f:
                free_search.search(c,self.cfg); out=free_search.search(c,self.cfg); self.assertEqual(f.call_count,1); self.assertTrue(out['providers']['jobicy']['cached'])
    def test_normalizers(self):
        for provider,row in [('himalayas',dict(guid='1',title='Software Engineer',companyName='X',applicationLink='https://example.com/job',locationRestrictions=['US'],pubDate=1700000000)),('remotive',dict(id=1,title='Software Engineer',company_name='X',url='https://remotive.com/job/1',candidate_required_location='USA')),('hackernews',dict(id=1,text='X | Software Engineer | Remote<p>Python',created_at=jobsearch.now()))]:
            self.assertEqual(free_search.normalize(provider,row)['company'],'X')
        self.assertIsNone(free_search.normalize('hackernews',dict(id=2,text='Unstructured comment')))
    def test_cancellation(self):
        with closing(jobsearch.db()) as c:
            active_search.setup(c); self.assertEqual(free_search.search(c,self.cfg,cancel=lambda:True)['new_listings'],0)
