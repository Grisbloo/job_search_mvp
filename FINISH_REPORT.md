# Job Search MVP — Finish Report (2027-01-01)

## What already existed (and works)
- Discovery: Greenhouse/Lever/Ashby + SmartRecruiters/Recruitee/Workable/
  Workday board scanning (`jobsearch.py`, `ats_extra.py`), ATS detection
  from careers URLs, free search feeds + optional Adzuna
  (`free_search.py`, `active_search.py`), USAJobs (`federal.py`),
  Gmail readonly sync + alert parsing (`integrations.py`,
  `alert_parser.py`), enrichment, Ollama advisory scoring
  (`intelligence.py`), Streamlit dashboard (`app.py`), automation cycle
  with lock/history (`automation.py cycle`), unified dedupe +
  previously-applied detection (`discovery.unified`), CSV/XLSX export.
- Existing tests: 6, all passing before changes.
- Missing/broken: no daily entrypoint or daily report, no application
  packet generation, no submission mechanism at all, no scheduler
  installer (only a caption in the dashboard), `psutil` and `openpyxl`
  used but absent from requirements.txt, profile.json still excluded
  CA/NY (contradicts relocation-OK), employers.csv empty (no boards to
  scan until imported), README stale (pre-dates v1.22 modules).

## What was built (in this copy)
- `daily_run.py` — single-command daily cycle: scan (best-effort via
  existing automation tasks) → unified scoring → eligibility gate
  (previously-applied dedupe, internship, experience-years cap,
  clearance, sponsorship) → top-N application packets → daily report
  (`reports/daily-YYYY-MM-DD.md` + CSV) with per-packet approve commands.
  **Dry-run/approval mode default ON: submits nothing.**
  `approve <packet_id>`, `--submit-approved` (dry-run unless
  `--enable-submissions` also passed), `--sample`, `--skip-scan`.
- `submitter.py` — pluggable submitters: DryRun (default), Packet
  handoff (JSON queue for human/browser agent), Playwright form-fill
  for Greenhouse/Lever/Ashby (optional dep, fills confident fields only,
  stops on CAPTCHA/MFA/unknown required questions, submits only
  approved packets with explicit enable flag). No CAPTCHA bypass.
  Honest status: Playwright path is implemented but NOT live-tested
  against real boards; packet mode is the reliable default.
- `profile.json` extended with rules + applicant + 8 distinct
  experience entries (salary $2k over range floor, $72k default,
  relocation OK incl. CA/NY, self-ID male/Hispanic/not veteran);
  `profile.example.json` is the open-source-clean template. No personal
  data hardcoded in code.
- `install_daily_task.ps1` — Windows Task Scheduler installer
  (daily 08:00 default, venv-aware, no-overlap, `-Uninstall`).
- `requirements.txt` += openpyxl, psutil; `requirements-submit.txt`
  (optional Playwright); `.gitignore` (private/, DB, reports/);
  README daily-run section; `test_daily_run.py` (13 new tests) and
  updated location test.
- Packet dedupe: `application_packets` table, unique per
  company/title/URL; second daily run creates 0 duplicate packets.

## Verification
- `python -m unittest discover`: **19 tests, OK** (6 existing + 13 new).
- Sample dry-run cycle (`daily_run.py --sample` in a temp copy):
  3 jobs seen, 2 eligible, 2 packets created (SampleCo ask $82,000 on
  $80–100k range; Example Labs ask $72,000 on $70–90k), senior role
  excluded, report + CSV written; rerun deduped both packets;
  `--submit-approved` without enable flag stayed dry-run.

## How to run daily
```powershell
cd C:\Users\night\Desktop\job_search_mvp
python daily_run.py                 # today's scan/packets/report
# read reports\daily-YYYY-MM-DD.md, then per packet:
python daily_run.py approve <packet_id>
python daily_run.py --submit-approved --enable-submissions
.\install_daily_task.ps1            # schedule daily 08:00 (dry-run)
```

## Still needs user's PC / decisions
1. Deploy files back (below) — nothing was written to the PC.
2. `employers.csv` is empty: import the audited employer workbook via
   dashboard Settings (or fill employers.csv) or scans find nothing new
   beyond search feeds/Gmail alerts already in the DB.
3. Optional: `pip install -r requirements.txt` (new openpyxl/psutil);
   Playwright only if he wants form-fill submission, then test headed
   on one approved packet before trusting it.
4. Gmail/Ollama/USAJobs/Adzuna configs live in `private/` on the PC
   (not copied here); daily scan uses them if present, skips gracefully
   if not.
5. Decide submission policy: packet handoff (agent/human submits) vs
   Playwright auto-submit; check target sites' terms either way.

## Deploy back to C:\Users\night\Desktop\job_search_mvp
Copy these files from this folder over the PC project (back up first,
especially jobs.sqlite3 and private/; do NOT overwrite jobs.sqlite3
or private/):
- New: daily_run.py, submitter.py, test_daily_run.py,
  install_daily_task.ps1, profile.example.json, requirements-submit.txt,
  .gitignore, FINISH_REPORT.md
- Changed: profile.json, requirements.txt, README.md, test_jobsearch.py
Then: `pip install -r requirements.txt`, `python -m unittest discover`,
`python daily_run.py --skip-scan` (dry-run against real DB), review
report, then `.\install_daily_task.ps1`.
