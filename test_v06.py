import unittest
import test_v05
from discovery import import_rows

class MasterImport(unittest.TestCase):
    def setUp(self):
        self.fixture=test_v05.Discovery(); self.fixture.setUp(); self.c=self.fixture.c
    def tearDown(self): self.fixture.tearDown()
    def test_repair_existing_import(self):
        import_rows(self.c,[['Employer'],['Example']],'employers')
        data=[['Employer','Best link','Original','Company profile'],['Example','https://jobs.lever.co/example/123','https://example.com','Example description']]
        self.assertEqual(import_rows(self.c,data,'employers'),(1,0))
        self.assertEqual(tuple(self.c.execute('select name,source,token,careers from employers').fetchone()),('Example','lever','example','https://jobs.lever.co/example/123'))
        self.assertEqual(self.c.execute('select description from employer_details').fetchone()[0],'Example description')
    def test_original_board_fallback(self):
        import_rows(self.c,[['Employer','Best link','Original','Company profile'],['Example','https://example.com/careers','https://job-boards.greenhouse.io/example','Example description']],'employers')
        self.assertEqual(tuple(self.c.execute('select source,token from employers').fetchone()),('greenhouse','example'))
    def test_idempotent_reimport(self):
        data=[['Employer','Best link','Company profile'],['Example','https://jobs.ashbyhq.com/example','Example description']]
        import_rows(self.c,data,'employers'); import_rows(self.c,data,'employers')
        self.assertEqual(self.c.execute('select count(*) from employers').fetchone()[0],1)
