from contextlib import closing
import unittest, sqlite3, tempfile
from pathlib import Path
from unittest.mock import patch
import automation, jobsearch
class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=patch.object(jobsearch,'ROOT',Path(self.tmp.name)); self.p.start()
    def tearDown(self): self.p.stop(); self.tmp.cleanup()
    def test_history(self):
        with patch('automation.sync_all',return_value={'a':{'messages_examined':1}}): automation.run_task('mail')
        with closing(jobsearch.db()) as c, c:
            self.assertEqual(c.execute('SELECT status FROM automation_history').fetchone()[0],'complete'); self.assertFalse(automation.due(c,'mail',.5)); self.assertFalse(c.execute('SELECT * FROM automation_lease').fetchone())
    def test_lock(self):
        with closing(jobsearch.db()) as c, c:
            automation.setup_automation(c); c.execute("INSERT INTO automation_lease VALUES(1,'other',0)")
        with self.assertRaises(RuntimeError): automation.run_task('scan')
    def test_cancel(self):
        automation.run_task('scan',cancel=lambda:True)
        with closing(jobsearch.db()) as c, c: self.assertEqual(c.execute('SELECT status FROM automation_history').fetchone()[0],'cancelled')
    def test_detection_history(self):
        with closing(jobsearch.db()) as c, c: c.execute("INSERT INTO employers VALUES('A','manual','','https://example.com')")
        with patch('automation.detect_employer',return_value=('manual','','not found')) as mock, patch('automation.time.sleep'):
            automation.run_task('detect'); automation.run_task('detect'); self.assertEqual(mock.call_count,1)

    def test_connection_closed(self):
        with closing(jobsearch.db()) as c, c:
            c.execute("SELECT 1")
        with self.assertRaises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")

    def test_transaction_rollback_and_close(self):
        with self.assertRaises(ValueError):
            with closing(jobsearch.db()) as c, c:
                c.execute("INSERT INTO employers VALUES('B','manual','','')")
                raise ValueError('rollback')
        with self.assertRaises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")
        with closing(jobsearch.db()) as check, check:
            self.assertIsNone(check.execute("SELECT name FROM employers WHERE name='B'").fetchone())
