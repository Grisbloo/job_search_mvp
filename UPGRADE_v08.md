# v0.8 upgrade
Stop Streamlit, back up the existing project and replace app.py, automation.py and test_v08.py. Preserve private/, jobs.sqlite3, profile.json and your virtual environment. Run `python -m unittest -q`, then launch Streamlit as usual. No new dependencies.

Automation page: start detection, career scans or Gmail sync in a background thread. Cancellation is cooperative, so an in-flight request may need to finish. Detection attempts persist for seven days; explicitly selecting an employer allows retry. Results and run status persist in SQLite. The UI worker stops if Streamlit itself exits.

For unattended discovery, create a Windows Task Scheduler task running the absolute path to your .venv/Scripts/python.exe with arguments `automation.py cycle`, and set Start in to your project directory. Repeat every 30 minutes; choose Do not start a new instance if already running. The cycle checks Gmail every 30 minutes and ATS discovery/scans every six hours. Timing is based on last attempt, including failed attempts. Do not use the old manual Gmail sync controls or edit imports/configuration while a scheduled job is running. No application submission is implemented.

If a process is forcibly killed, the persistent automation lease may remain. Only after verifying all automation processes have stopped, run `python automation.py recover-lock`. This marks abandoned running history rows interrupted. The scheduler has no auto-start installer; you must configure it. USAJobs and full description retrieval remain pending.
