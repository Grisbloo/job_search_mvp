import unittest, tempfile, json, io
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import jobsearch, intelligence as ai, job_export
from openpyxl import load_workbook
class QueueTests(unittest.TestCase):
    def test_batches(self):
        with tempfile.TemporaryDirectory() as d, patch.object(jobsearch,'ROOT',Path(d)), closing(jobsearch.db()) as c:
            jobs=[dict(key=str(i),company='A',title=str(i),location='TX',description='Python',score=90-i,eligible=True) for i in range(4)]
            calls=[]
            def loader(m,cv,j):
                calls.append(j['key'])
                if j['key']=='0': raise ValueError('bad')
                return dict(score=80,verdict='review',summary='ok',requirements=[])
            with patch('discovery.unified',return_value=jobs), patch.object(ai,'resume',return_value={'text':'Python'}):
                ai.analyze(c,batch=2,loader=loader)
                ai.analyze(c,batch=2,loader=loader)
                self.assertEqual(calls,['0','0','0','1','2','3'])
                self.assertEqual(ai.analyze(c,loader=loader)['analyzed'],0)
                ai.analyze(c,loader=loader,mode='retry'); self.assertEqual(calls[-3:],['0']*3)
    def test_export(self):
        j=dict(company='=1+1',title='Engineer',url='https://example.com/job',status='new',availability='unknown',imported=jobsearch.now())
        self.assertEqual(job_export.new_jobs([j,{**j,'previously_applied':True},{**j,'availability':'closed'}]),[j])
        self.assertIn(b"'=1+1",job_export.csv_bytes([j]))
        ws=load_workbook(io.BytesIO(job_export.xlsx_bytes([j]))).active
        self.assertEqual(ws['D2'].hyperlink.target,j['url']); self.assertEqual(ws['A2'].data_type,'s')
