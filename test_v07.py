import unittest
from unittest.mock import patch
from ats_extra import detect_url, discover, smartrecruiters, recruitee, workable, workday
class TestATS(unittest.TestCase):
    def test_urls(self):
        for url,expected in [('https://jobs.smartrecruiters.com/Foo',('smartrecruiters','Foo')),('https://foo.recruitee.com/o/role',('recruitee','foo')),('https://apply.workable.com/foo/j/abc',('workable','foo')),('https://foo.wd1.myworkdayjobs.com/en-US/Careers/job/abc',('workday','foo.wd1.myworkdayjobs.com:Careers')),('https://boards.greenhouse.io/embed/job_board?for=foo',('greenhouse','foo')),('https://apply.workable.com/j/abc',('manual',''))]: self.assertEqual(detect_url(url),expected)
    def test_embed(self):
        self.assertEqual(discover('https://example.com/careers',lambda u:(u,'<iframe src="https://jobs.lever.co/foo"></iframe>'))[:2],('lever','foo'))
    def test_ambiguous(self):
        self.assertEqual(discover('https://example.com',lambda u:(u,'<a href="https://jobs.lever.co/foo">A</a><a href="https://jobs.ashbyhq.com/bar">B</a>'))[0],'manual')
    def test_smart(self):
        with patch('ats_extra.get_json',side_effect=[{'content':[{'id':'1','name':'Engineer'}],'totalFound':2},{'content':[{'id':'2','name':'Developer'}],'totalFound':2}]): self.assertEqual(len(list(smartrecruiters('foo'))),2)
    def test_incomplete(self):
        with patch('ats_extra.get_json',return_value={'content':[],'totalFound':1}):
            with self.assertRaises(ValueError): list(smartrecruiters('foo'))
    def test_recruitee(self):
        with patch('ats_extra.get_json',return_value={'offers':[{'id':1,'title':'Engineer','careers_url':'https://foo.recruitee.com/o/test','description':'<p>Python</p>'}]}): self.assertEqual(list(recruitee('foo'))[0][4].strip(),'Python')
    def test_workable(self):
        with patch('ats_extra.get_json',return_value={'jobs':[{'shortcode':'ABC','title':'Engineer'}]}): self.assertEqual(list(workable('foo'))[0][0],'ABC')
    def test_workday(self):
        with patch('ats_extra.get_json',return_value={'total':1,'jobPostings':[{'externalPath':'/job/abc','title':'Engineer'}]}): self.assertEqual(list(workday('foo.wd1.myworkdayjobs.com:Careers'))[0][3],'https://foo.wd1.myworkdayjobs.com/Careers/job/abc')
