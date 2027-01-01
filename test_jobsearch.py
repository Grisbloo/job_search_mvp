import unittest,json
from jobsearch import rank,ROOT,plain
class Tests(unittest.TestCase):
    def test_rank(self):
        p=json.loads((ROOT/'profile.json').read_text())
        self.assertGreaterEqual(rank('Junior Software Developer','Texas','Python C# SQL',p)[0],75)
        self.assertEqual(rank('Senior Software Engineer','Texas','Python',p)[0],0)
        # relocation OK: CA/NY no longer excluded in profile.json
        self.assertGreater(rank('Software Engineer','San Francisco, CA','Python',p)[0],0)
    def test_html(self): self.assertEqual(plain('<p>Hello</p>'),'Hello')
if __name__=='__main__': unittest.main()
