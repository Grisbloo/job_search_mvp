"""Independent discovery export; never changes application status."""
import csv, io
from discovery import safe_url, date
from datetime import datetime, timezone, timedelta
FIELDS=['company','title','location','url','sources','imported','evidence_date','score','ai_score','ai_verdict','availability','freshness','eligible','status','description']
def new_jobs(jobs, days=7):
    cutoff=datetime.now(timezone.utc)-timedelta(days=days)
    return [j for j in jobs if j.get('status')=='new' and not j.get('previously_applied') and j.get('availability')!='closed' and safe_url(j.get('url','')) and date(j.get('imported')) and date(j['imported'])>=cutoff]
def cell(v):
    if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')): return "'"+v
    return v

def csv_bytes(jobs):
    out=io.StringIO(); w=csv.writer(out); w.writerow(FIELDS)
    for j in jobs: w.writerow([cell(j.get(k)) for k in FIELDS])
    return out.getvalue().encode('utf-8-sig')
def xlsx_bytes(jobs):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    wb=Workbook(); ws=wb.active; ws.title='New jobs'; ws.append(FIELDS)
    for j in jobs:
        ws.append([ILLEGAL_CHARACTERS_RE.sub('',v)[:32767] if isinstance(v:=cell(j.get(k)),str) else v for k in FIELDS])
        if safe_url(j['url']): ws.cell(ws.max_row,4).hyperlink=j['url']; ws.cell(ws.max_row,4).style='Hyperlink'
    for c in ws[1]: c.font=Font(bold=True)
    ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
    for col in 'ABCDEFGHIJKLMNO': ws.column_dimensions[col].width=24
    ws.column_dimensions['D'].width=65
    out=io.BytesIO(); wb.save(out); return out.getvalue()
