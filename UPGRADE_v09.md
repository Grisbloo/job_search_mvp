# Job Search Automation v0.9
Stop Streamlit and any scheduled automation process; back up the project and database. Extract this patch into the existing project, retaining private/, jobs.sqlite3, profile.json and all other files. Includes v0.8.1 connection fixes. No new dependencies. Run `python -m unittest -q` (50 tests), then `python -m streamlit run app.py --server.address 127.0.0.1`.

## USAJobs
Request an API key at https://developer.usajobs.gov/apirequest/index. In Settings enter the registration email and API key, search terms (defaults to five computing roles), optional location (blank means nationwide), and page cap (default 3 pages of 100 results per term). Save. In Automation click Search USAJobs. Credentials are stored in private/usajobs.json; do not commit this file or disclose its contents. The USAJobs source is unofficial and not endorsed by OPM. Search defaults to public vacancies; actual eligibility must be reviewed, including hiring paths, education and GPA. Search result absence is not proof of closure. Explicit closing dates are checked at discovery and display time. Search results can be truncated; partial runs appear in history. Dates without offsets are treated as Eastern time; if timezone data is unavailable on Windows, a conservative UTC-5 fallback is used. `python -m pip install tzdata` improves timezone accuracy if needed.

## Enrichment
Automation > Enrich job descriptions retrieves Workday and SmartRecruiters job details in a bounded batch. It stores text and re-ranks matches, retains existing descriptions through summary-only scans, and records retrieval history. Failures are retried after seven days; successful details refresh after a day. Job Discovery includes a description inspector and federal metadata columns. No LinkedIn/Indeed scraping or submission is added.

## Commands
`python automation.py federal`
`python automation.py enrich --batch 50`
`python automation.py cycle` includes configured federal searches every six hours and enrichment every 30 minutes, using the existing scheduler. These are due intervals, not guarantees. Live endpoints and Windows/Streamlit behavior require local verification. Tests use mocked responses, not live network calls. Existing heuristic matching is not definitive eligibility. No applications are submitted.
