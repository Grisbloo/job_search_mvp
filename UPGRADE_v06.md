# v0.6 upgrade
Stop Streamlit, back up the project and database, then copy app.py, discovery.py and test_v06.py into the existing project. Preserve private/, jobs.sqlite3, profile.json and all other files. No new dependencies.

Restart Streamlit. Use sidebar navigation. Job Discovery contains maximum evidence age and minimum match score; these persist across navigation in the current session and also control the queue and dashboard. Correspondence settings likewise persist within the session.

In Settings, upload Victor_Job_Audit_Master.xlsx again, select Audit, then Import Employer audit. Re-import updates existing rows. Best link and Company profile are now recognized, with Original as a fallback or supported-board candidate. A test against the actual master workbook yielded 765 rows, 765 nonempty URLs and descriptions, and 55 recognized board configurations (43 Greenhouse, 8 Lever, 4 Ashby). These are syntactic matches, not verified live boards. Existing application history is not touched. Scan selected supported boards; failures are displayed without closing existing jobs. Use Configure career board to assign a known direct supported board URL to a manual employer. No guessing or web crawling is performed.

Tests: python -m unittest -q. Streamlit runtime and live network scans have not been tested in the build environment.
