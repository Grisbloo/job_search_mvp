# Job Search MVP

Python 3.10+; no dependencies. Run from this directory. The employer CSV is intentionally empty: the prior 765-company workbook is not attached in this chat, so no companies or board tokens are fabricated.

1. Edit `employers.csv`: columns name,source,token,careers. Supported sources: greenhouse, lever, ashby. Use the actual board slug from the employer's hosted board URL (e.g. boards.greenhouse.io/SLUG, jobs.lever.co/SLUG, jobs.ashbyhq.com/SLUG). Use `manual` for unsupported employers; these are logged, not silently skipped.
2. Edit `profile.json` to verify your preferences and skills. The default is an initial approximation, not a verified resume. Scores are heuristic, not probability or eligibility guarantees. Read actual requirements before applying; location filters can exclude multi-location listings.
3. Run:

```sh
python jobsearch.py import employers.csv
python jobsearch.py scan
python jobsearch.py queue --min-score 55
python jobsearch.py report
```

The scan preserves application status, deduplicates by employer/source/posting ID, logs failures, and marks missing postings inactive only after a successful retrieval. Cross-board duplicate detection is not implemented. The queue is CSV, suitable for Excel. Database is SQLite. To approve a reviewed listing: `python jobsearch.py status 1 approved`. After independently confirming a submission: `python jobsearch.py status 1 submitted`.

## Muse handoff
No Muse API is assumed or implemented. Open the CSV and give Muse only a reviewed listing URL and the approved application packet using the instructions in MUSE.md. Do not provide passwords in CSV. There is no automatic submission in this MVP. Confirm the availability and terms of your chosen browser agent and job sites before integration. Respect robots/access rules and rate limits; no CAPTCHA bypass.

## Next steps
Import actual audited employer list and classify board types; add USAJobs and other permitted sources; stronger matching with structured eligibility and an optional local model; application agent integration; Gmail read-only tracking; scheduler and dashboard. Schedule only after verifying sources and reasonable request intervals. The project currently uses one sequential request per board with a one-second pause; no retries or pagination beyond the default board endpoints. Network calls must be tested on your machine.

## v0.2: Gmail, alerts and résumé upload
Install optional dependencies: `python -m pip install -r requirements.txt`.
Run `python -m streamlit run app.py --server.address 127.0.0.1` for the local dashboard.
Upload PDF, DOCX or text résumés in the Résumé tab, or use `python jobsearch.py resume path/to/resume.pdf`. The latest document replaces the skills used for ranking and existing career-site jobs are rescored; older documents are retained privately. Skill detection is keyword-based, not a validated extraction of experience or eligibility. Search preferences remain in profile.json. Inspect detected skills after uploading. Scanned PDFs require a text layer.

Gmail setup: follow https://developers.google.com/workspace/gmail/api/quickstart/python to enable Gmail API and create a Desktop OAuth client. Save its downloaded JSON as `private/credentials.json` (create private folder if absent). Run `python jobsearch.py mail-sync` and authorize in your browser. Only gmail.readonly is requested; the token is stored locally. This is independent of the ChatGPT Gmail connection. Never commit private/ or share tokens. Use `python jobsearch.py mail-sync --days 90 --limit 1000` for a larger pass. A capped sync always starts with newest results, so increase the cap for older messages.

Enable daily Indeed and LinkedIn email alerts in their own websites. The sync extracts recognizable direct US Indeed and LinkedIn job IDs from email HTML and stores them in a separate alert review inbox. It does not follow tracking redirects, scrape the sites, infer company/location from incomplete links, or automatically approve alerts. `python jobsearch.py alerts` displays those links. `python jobsearch.py mail-events` shows candidate status events; classifications require manual verification and never mutate job status. The application queue remains employer-API jobs only until alerts are enriched and cross-source duplicates are resolved. The active resume file is available in the dashboard for manual Muse handoff; Muse dispatch remains unimplemented. Live Gmail, real alert formats and PDF/DOCX extraction require local validation.

## v0.3 upgrade (existing installation)
Stop Streamlit (Ctrl+C). Back up the entire existing project, especially jobs.sqlite3 and private/. Extract this release separately and copy **only app.py, integrations.py, jobsearch.py, test_v03.py, README.md** into the existing project, replacing those files. Do not replace profile.json, employers.csv, credentials or your database. No new packages are needed. Restart Streamlit with the same command. The database migration is additive and preserves old records.

In Settings, click Import existing v0.2 Gmail authorization. It verifies the address with Gmail before assigning the token. If the old token is invalid, enter the address and connect again. Connect the second address separately, selecting the matching Google account in the browser. Both must appear in Settings. The old token file is retained as a backup; after verifying migration, you may remove it locally. Disconnect locally does not revoke Google's access; it removes the account-specific token and registry entry. Do not use the legacy import again if you intend to stay disconnected.

In Correspondence, choose 365 days and sync all accounts. Records are isolated by account and message ID, job alert IDs deduplicated across mailboxes, and alert origins recorded. The old correspondence remains under Legacy records; new records are reingested under the verified account, so legacy and new views can overlap. Filters suppress common non-job notifications but may miss relevant emails or retain false positives. No status is updated automatically. The sync cap includes already processed messages; increase it for deeper history if more_pages is true. No Gmail history API incremental cursor yet.

For unattended sync, use Windows Task Scheduler with the existing virtual environment Python executable and arguments `jobsearch.py mail-sync --days 30 --limit 2000`, working directory set to the project folder. Set the task to avoid overlapping instances. This command never opens an authorization browser and reports errors per mailbox. Refresh tokens can still be revoked by Google or the user; reconnect in Settings if needed. No schedule is installed automatically. Live two-account authorization, refresh behavior and real-world alert formats require validation on your computer.

The six-tab dashboard includes manual status changes and the existing resume workflow. Job alerts are still review-only; employer workbook import, historical application reconciliation, cross-provider deduplication, direct LinkedIn/Indeed search and Muse dispatch are not implemented in this release.

## Daily run (once-a-day automation)

`daily_run.py` is the unattended entrypoint: scan boards/search feeds,
score, apply eligibility + already-applied dedupe, generate application
packets for the top matches, and write `reports/daily-YYYY-MM-DD.md`
(+ CSV). **Approval mode is on by default — the daily run submits
nothing.**

```sh
python daily_run.py                 # scan + score + packets + report (dry-run)
python daily_run.py --skip-scan     # existing DB only
python daily_run.py --sample        # demo with sample jobs
python daily_run.py approve <packet_id>
python daily_run.py --submit-approved                    # dry-run submit
python daily_run.py --submit-approved --enable-submissions  # real submit
```

Rules and applicant data live in `profile.json` (see
`profile.example.json`): salary ask = $2k above a posted range floor
($72k default), relocation, experience entries, self-ID. Nothing
personal is hardcoded; never commit `profile.json`, `private/`, or
`jobs.sqlite3` (see `.gitignore`).

Schedule it on Windows (daily 08:00, dry-run only):

```powershell
.\install_daily_task.ps1            # install
.\install_daily_task.ps1 -Uninstall # remove
```

Submission is pluggable (`submitter.py`): dry-run (default), packet
handoff for a human/browser agent, or optional Playwright form-fill for
Greenhouse/Lever/Ashby (`pip install -r requirements-submit.txt`, then
`playwright install chromium`). The Playwright submitter fills only
confidently identified fields, stops on CAPTCHA/MFA/unknown required
questions, and clicks Submit only for approved packets when
`--enable-submissions` is passed. No CAPTCHA bypass; respect site terms
and rate limits — some employers/ATS restrict automated submission, in
which case use packet mode.
