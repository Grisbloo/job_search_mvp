import unittest
from integrations import canonical_job,alert_links,classify
class Tests(unittest.TestCase):
    def test_links(self):
        self.assertEqual(canonical_job('https://www.linkedin.com/jobs/view/1234/?trk=x')[1],'1234')
        self.assertEqual(canonical_job('https://www.indeed.com/viewjob?jk=abc&from=email')[1],'abc')
        self.assertIsNone(canonical_job('https://indeed.com.evil.test/viewjob?jk=abc'))
        self.assertEqual(len(list(alert_links('<a href="https://www.indeed.com/viewjob?jk=abc">Developer</a><a href="https://www.indeed.com/viewjob?jk=abc">Again</a>'))),1)
    def test_status(self): self.assertEqual(classify('Thank you for applying',''),'submitted')
