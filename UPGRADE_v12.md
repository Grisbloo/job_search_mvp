# v0.12 — Free discovery
Stop Streamlit and standalone automation. Back up project and replace files from patch. Preserve private/, jobs.sqlite3, profile.json, employers.csv and virtual environment. No new packages. Run `python -m unittest -q`, then `python -m streamlit run app.py --server.address 127.0.0.1`.

Settings > Active job search: choose free providers, edit role searches, enable scheduled active searches if desired, save. Existing Adzuna credentials are retained but paid access is disabled by default. Search Now or `python automation.py search` runs enabled providers without credentials. `python automation.py cycle` includes search when enabled. Existing saved scheduling setting is preserved.

Jobicy (US region), Himalayas (bounded recent browse pages), Remotive (public feed), Hacker News (latest hiring thread, conservative pipe-separated headers). Local title keyword filtering; free providers do not use the Adzuna location field. Remote eligibility and availability must be manually checked. Results are leads, not confirmed openings. Feed caches last six hours, Remotive 24 hours. No automatic application. Provider errors recorded individually. New employer count identifies employers absent from existing employer/job tables; no automatic employer board configuration from aggregator links. Existing source attribution retained. Feeds may be incomplete, stale or rate limited. AI query generation, public career page JSON-LD crawling, broader on-site search and persistent task queue remain pending.

References: https://jobicy.com/jobs-rss-feed ; https://himalayas.app/docs/remote-jobs-api ; https://remotive.com/api/remote-jobs ; https://hn.algolia.com/api .
Tests are mocked, not live HTTP or Windows/Streamlit GUI checks.
