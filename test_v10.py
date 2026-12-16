import unittest, tempfile, json
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
import intelligence as ai, jobsearch

class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.p=patch.object(jobsearch,'ROOT',Path(self.tmp.name)); self.p.start(); self.addCleanup(self.p.stop)
        self.cv={'sha256':'a','text':'Python developer with SQL experience.'}
        self.job={'key':'career:1','title':'Software Engineer','company':'A','location':'TX','description':'Python and SQL','score':75,'eligible':True}
        self.result={'score':85,'verdict':'match','summary':'Evidence present','requirements':[{'requirement':'Python','type':'mandatory','status':'supported','evidence':'Python developer'}]}
    def test_unknown(self):
        self.result['requirements'][0]['status']='unknown'; self.assertEqual(ai.validate(self.result)['verdict'],'review')
    def test_gap(self):
        self.result['requirements'][0]['status']='gap'; self.assertEqual(ai.validate(self.result)['verdict'],'gap')
    def test_bad_score(self):
        self.result['score']=101; self.assertRaises(ValueError,ai.validate,self.result)
    def test_cache_version(self):
        old=ai.fingerprint(self.job,self.cv,'model'); self.job['description']='new requirements'; self.assertNotEqual(old,ai.fingerprint(self.job,self.cv,'model'))
    def test_model_change(self):
        self.assertNotEqual(ai.fingerprint(self.job,self.cv,'a'),ai.fingerprint(self.job,self.cv,'b'))
    def test_analysis_and_resume_invalidation(self):
        folder=jobsearch.ROOT/'private'; folder.mkdir(); (folder/'active_resume.json').write_text(json.dumps(self.cv))
        with closing(jobsearch.db()) as c, patch('discovery.unified',return_value=[self.job]):
            self.assertEqual(ai.analyze(c,loader=lambda *args:self.result)['analyzed'],1)
            self.assertEqual(ai.assessments(c,[self.job])[0]['ai_score'],85)
            self.assertEqual(ai.analyze(c,loader=lambda *args:self.result)['analyzed'],0)
            self.cv['text']='Updated resume'; (folder/'active_resume.json').write_text(json.dumps(self.cv))
            self.assertEqual(ai.assessments(c,[self.job])[0]['ai_verdict'],'outdated')
    def test_config_opt_in(self):
        self.assertFalse(ai.config()['enabled']); ai.save_config('llama3.1:8b',True,5); self.assertEqual(ai.config()['batch'],5)
    def test_missing_resume(self):
        with closing(jobsearch.db()) as c: self.assertRaises(ValueError,ai.analyze,c)
