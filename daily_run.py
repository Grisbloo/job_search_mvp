"""Once-a-day unattended job-search cycle.

    python daily_run.py                # dry-run (default): scan, score,
                                       # queue top matches, write packets
                                       # + daily report. Submits NOTHING.
    python daily_run.py --skip-scan    # use existing DB only
    python daily_run.py --sample       # seed sample jobs (demo/testing)
    python daily_run.py approve KEY    # approve a packet for submission
    python daily_run.py --submit-approved --enable-submissions
                                       # actually submit approved packets
                                       # (Playwright if available, else
                                       # packet handoff). Both flags required.
    python daily_run.py --auto --popup # hands-off: scan (parallel), packet,
                                       # auto-approve + submit top matches,
                                       # pop the HTML report open when done.
                                       # This is what the scheduled task runs.

Approval mode is ON by default: packets wait in 'awaiting_approval' and
no submission happens without an explicit approve + both submit flags.
All personal data comes from profile.json (see profile.example.json);
nothing personal is hardcoded here.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

DEFAULT_RULES = {
    "salary_floor_default": 72000,
    "salary_above_range_floor": 2000,
    "relocation_ok": True,
    "max_applications_per_day": 10,
    "min_score": 55,
    "max_experience_years_required": 2,
}


def load_profile(path: Path | None = None) -> dict:
    p = json.loads((path or ROOT / "profile.json").read_text(encoding="utf-8"))
    p["rules"] = {**DEFAULT_RULES, **p.get("rules", {})}
    p.setdefault("applicant", {})
    p.setdefault("experience", [])
    p.setdefault("skills", [])
    return p


# ---------------------------------------------------------------- salary
def parse_salary_range(text: str) -> tuple[int, int] | None:
    """Return (floor, ceiling) in USD/year from posting text, or None."""
    t = (text or "").replace(",", "")
    m = re.search(
        r"\$\s?(\d{2,3})(?:\.\d+)?\s?k?\s*(?:-|–|—|to)\s*\$?\s?(\d{2,3})(?:\.\d+)?\s?k\b",
        t, re.I)
    if not m:
        m = re.search(
            r"\$\s?(\d{5,6})\s*(?:-|–|—|to)\s*\$?\s?(\d{5,6})", t)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            return (lo, hi) if 20000 <= lo <= hi <= 1000000 else None
        return None
    lo, hi = int(m.group(1)), int(m.group(2))
    if lo < 1000:
        lo *= 1000
    if hi < 1000:
        hi *= 1000
    return (lo, hi) if 20000 <= lo <= hi <= 1000000 else None


def salary_ask(job: dict, profile: dict) -> int:
    rules = profile["rules"]
    rng = parse_salary_range(job.get("description", ""))
    if rng:
        return max(rules["salary_floor_default"],
                   rng[0] + rules["salary_above_range_floor"])
    return rules["salary_floor_default"]


# ------------------------------------------------------------ eligibility
US_STATES = {
    "alabama","alaska","arizona","arkansas","california","colorado",
    "connecticut","delaware","florida","georgia","hawaii","idaho","illinois",
    "indiana","iowa","kansas","kentucky","louisiana","maine","maryland",
    "massachusetts","michigan","minnesota","mississippi","missouri","montana",
    "nebraska","nevada","new hampshire","new jersey","new mexico","new york",
    "north carolina","north dakota","ohio","oklahoma","oregon","pennsylvania",
    "rhode island","south carolina","south dakota","tennessee","texas","utah",
    "vermont","virginia","washington","west virginia","wisconsin","wyoming",
    "district of columbia","puerto rico"}
US_ABBR = {"AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL",
           "IN","IA","KS","KY","LA","ME","MD","MA","MI","MN","MS","MO","MT",
           "NE","NV","NH","NJ","NM","NY","NC","ND","OH","OK","OR","PA","RI",
           "SC","SD","TN","TX","UT","VT","VA","WA","WV","WI","WY","DC","PR"}
NON_US = {
    "malta","malaga","málaga","tallinn","budapest","athens","brazil","brasil",
    "spain","estonia","hungary","greece","portugal","germany","france",
    "netherlands","amsterdam","berlin","munich","london","united kingdom",
    "england","scotland","ireland","dublin","poland","warsaw","krakow",
    "romania","bucharest","bulgaria","sofia","croatia","zagreb","serbia",
    "ukraine","kyiv","india","bangalore","bengaluru","hyderabad","pune",
    "canada","toronto","vancouver","mexico","argentina","colombia","chile",
    "peru","israel","tel aviv","haifa","australia","sydney","melbourne",
    "singapore","japan","tokyo","korea","seoul","china","beijing","shanghai",
    "philippines","manila","vietnam","indonesia","jakarta","thailand",
    "bangkok","malaysia","kuala lumpur","sweden","stockholm","norway","oslo",
    "denmark","copenhagen","finland","helsinki","switzerland","zurich",
    "austria","vienna","belgium","brussels","italy","milan","rome",
    "czech","prague","slovakia","bratislava","lithuania","vilnius",
    "latvia","riga","cyprus","limassol","nicosia","dubai","uae","qatar",
    "saudi","egypt","cairo","nigeria","lagos","kenya","nairobi",
    "south africa","cape town","new zealand","auckland","emea","apac","latam"}


def location_ok(location: str, profile: dict) -> tuple[bool, str]:
    """US-only gate (profile rules.us_only, default True): applicant is a
    US citizen without foreign work authorization, so a Malta/Malaga/
    Brazil posting is ineligible no matter the score. 'Remote' with no
    country is treated as unknown-but-allowed only if it says US/USA/
    Americas; bare 'Remote' passes (board is usually US-scoped) but a
    named non-US place never does."""
    if not profile["rules"].get("us_only", True):
        return True, ""
    loc = (location or "").strip()
    low = loc.lower()
    if not low:
        return False, "no location"
    if any(place in low for place in NON_US):
        return False, f"non-US location: {loc}"
    if re.search(r"\b(usa|united states|u\.s\.|us)\b", low):
        return True, ""
    if any(state in low for state in US_STATES):
        return True, ""
    if re.search(r",\s*([A-Z]{2})\b", loc) and \
            re.search(r",\s*([A-Z]{2})\b", loc).group(1) in US_ABBR:
        return True, ""
    if "remote" in low:
        return True, ""
    return False, f"unrecognized/non-US location: {loc}"


def eligibility(job: dict, profile: dict) -> tuple[bool, list[str]]:
    """Conservative gate on top of discovery.unified()'s eligible flag."""
    reasons: list[str] = []
    title = (job.get("title") or "").lower()
    desc = (job.get("description") or "").lower()
    if job.get("previously_applied"):
        reasons.append("previously applied (dedupe)")
    if job.get("availability") != "open":
        reasons.append(f"availability={job.get('availability')}")
    if re.search(r"\b(intern|internship|co-?op)\b", title):
        reasons.append("internship/co-op")
    years = [int(y) for y in re.findall(r"\b(\d{1,2})\+?\s+years?\b", desc)]
    max_years = profile["rules"]["max_experience_years_required"]
    if years and min(years) > max_years:
        reasons.append(f"requires {min(years)}+ years (cap {max_years})")
    if "security clearance" in desc and not profile["applicant"].get("clearance"):
        reasons.append("requires security clearance")
    if re.search(r"no (visa )?sponsorship|must be (a )?us citizen", desc) \
            and profile["applicant"].get("needs_sponsorship"):
        reasons.append("sponsorship conflict")
    ok_loc, loc_reason = location_ok(job.get("location", ""), profile)
    if not ok_loc:
        reasons.append(loc_reason)
    return (not reasons), reasons


# ---------------------------------------------------------------- packet
def packet_id(job: dict) -> str:
    raw = f"{job.get('company')}|{job.get('title')}|{job.get('url')}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def build_packet(job: dict, profile: dict) -> dict:
    a = profile["applicant"]
    ask = salary_ask(job, profile)
    name = a.get("full_name", "")
    first, _, last = name.partition(" ")
    skills = ", ".join(profile["skills"][:8])
    experience_lines = [
        f"- {e['title']}, {e['organization']} ({e['dates']}): {e['summary']}"
        for e in profile["experience"]
    ]
    cover = (
        f"Hello {job['company']} team,\n\n"
        f"I'm applying for the {job['title']} role. "
        f"{a.get('summary', '')}\n\n"
        f"Relevant experience:\n" + "\n".join(experience_lines[:4]) + "\n\n"
        f"Core skills: {skills}. "
        + ("I'm willing to relocate for this role. "
           if profile["rules"]["relocation_ok"] else "")
        + f"My salary expectation is ${ask:,}.\n\n"
        f"Thank you for your consideration,\n{name}"
    )
    answers = {
        "full_name": name, "first_name": first, "last_name": last,
        "email": a.get("email", ""), "phone": a.get("phone", ""),
        "linkedin": a.get("linkedin", ""), "github": a.get("github", ""),
        "portfolio": a.get("portfolio", ""),
        "salary_ask": ask,
        "relocation": "Yes, willing to relocate"
        if profile["rules"]["relocation_ok"] else "No",
        "work_authorization": a.get("work_authorization", ""),
        "sponsorship": "No" if not a.get("needs_sponsorship") else "Yes",
        "cover_letter": cover,
        # Self-ID only ever filled from explicit profile config.
        "self_id": a.get("self_id", {}),
        "experience_entries": profile["experience"],
    }
    return {
        "packet_id": packet_id(job),
        "state": "awaiting_approval",
        "created": datetime.now(timezone.utc).isoformat(),
        "job": {k: job.get(k) for k in
                ("key", "company", "title", "location", "url", "source",
                 "score", "reason")},
        "answers": answers,
    }


def setup_packets(c) -> None:
    c.execute("""CREATE TABLE IF NOT EXISTS application_packets(
        packet_id TEXT PRIMARY KEY, job_key TEXT, company TEXT, title TEXT,
        url TEXT, state TEXT, created TEXT, packet_json TEXT)""")
    c.commit()


def save_packet(c, packet: dict) -> bool:
    """Insert if new; returns False when deduped (already packeted)."""
    cur = c.execute(
        "INSERT OR IGNORE INTO application_packets VALUES(?,?,?,?,?,?,?,?)",
        (packet["packet_id"], packet["job"].get("key"), packet["job"]["company"],
         packet["job"]["title"], packet["job"]["url"], packet["state"],
         packet["created"], json.dumps(packet)))
    c.commit()
    return cur.rowcount > 0


# ------------------------------------------------------------------ scan
def run_scan(workers: int = 8) -> list[str]:
    """Parallel board scan + search feeds. Failures reported, not fatal.

    Boards are independent employers, so fetching them concurrently (each
    worker with its own DB connection, WAL mode) cuts the old sequential
    one-board-per-second scan from minutes to well under one. Per-board
    request rate is unchanged: still one request per employer per run.
    """
    notes = []
    # Convert manual employers to scannable ATS boards, 100/day rotation:
    # fetch each careers page, detect Greenhouse/Lever/Ashby/etc. This is
    # the big unlock -- most of the 765 imported employers start manual.
    try:
        from concurrent.futures import ThreadPoolExecutor
        from datetime import timedelta
        from discovery import detect_employer
        from jobsearch import db as _db
        import automation as _auto
        c = _db()
        try:
            _auto.setup_automation(c)
            cutoff = (datetime.now(timezone.utc)
                      - timedelta(days=7)).isoformat()
            recent = {r[0] for r in c.execute(
                "SELECT name FROM ats_detection_history WHERE checked>?",
                (cutoff,))}
            manual = [dict(r) for r in c.execute(
                "SELECT * FROM employers WHERE source='manual' "
                "AND careers != '' ORDER BY name")
                if r["name"] not in recent][:100]
        finally:
            c.close()

        def detect_one(e):
            conn = _db()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=30000")
                provider, _token, _note = detect_employer(conn, e)
                with conn:
                    conn.execute(
                        "INSERT INTO ats_detection_history VALUES(?,?,?) "
                        "ON CONFLICT(name) DO UPDATE SET "
                        "checked=excluded.checked, result=excluded.result",
                        (e["name"],
                         datetime.now(timezone.utc).isoformat(), provider))
                return provider
            except Exception:
                return "manual"
            finally:
                conn.close()

        if manual:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                found = sum(1 for pr in pool.map(detect_one, manual)
                            if pr != "manual")
            notes.append(f"detect: {len(manual)} checked, "
                         f"{found} new boards")
    except Exception as exc:
        notes.append(f"detect: skipped ({exc})")
    try:
        from concurrent.futures import ThreadPoolExecutor
        from discovery import scan_board
        from jobsearch import ADAPTERS, db
        c = db()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            employers = [dict(r) for r in c.execute(
                "SELECT * FROM employers ORDER BY name")
                if r["source"] in ADAPTERS]
        finally:
            c.close()

        def one(e):
            conn = db()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=30000")
                return e["name"], scan_board(conn, e), None
            except Exception as exc:
                return e["name"], 0, str(exc)
            finally:
                conn.close()

        errors = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for _name, _n, err in pool.map(one, employers):
                errors += bool(err)
        notes.append(f"scan: {len(employers)} boards"
                     + (f", {errors} errors" if errors else ""))
    except Exception as exc:
        notes.append(f"scan unavailable ({exc})")
    try:
        import automation
        automation.run_task("search")
        notes.append("search: done")
    except Exception as exc:
        notes.append(f"search: skipped ({exc})")
    return notes


SAMPLE_JOBS = [
    ("SampleCo", "greenhouse", "s1", "Junior Software Developer", "Austin, TX",
     "https://boards.greenhouse.io/sampleco/jobs/s1",
     "Python SQL Git. Salary $80k-$100k. Entry level, 0-2 years."),
    ("Example Labs", "lever", "s2", "Associate Software Engineer", "Remote, US",
     "https://jobs.lever.co/examplelabs/s2",
     "Java PostgreSQL Linux testing. $70,000 - $90,000."),
    ("OldCorp", "ashby", "s3", "Senior Software Engineer", "Remote, US",
     "https://jobs.ashbyhq.com/oldcorp/s3", "Python. 8+ years required."),
]


def seed_sample(c) -> None:
    from jobsearch import now, rank
    from integrations import current_profile
    p = current_profile()
    for company, source, ext, title, loc, url, desc in SAMPLE_JOBS:
        score, reason = rank(title, loc, desc, p)
        c.execute(
            """INSERT OR REPLACE INTO jobs(company,source,external_id,title,
               location,url,description,score,reason,status,first_seen,last_seen,active)
               VALUES(?,?,?,?,?,?,?,?,?,'new',?,?,1)""",
            (company, source, ext, title, loc, url, desc, score, reason,
             now(), now()))
    c.commit()


# ---------------------------------------------------------------- report
def write_report(report_dir: Path, summary: dict, packets: list[dict]) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = report_dir / f"daily-{day}.md"
    lines = [f"# Daily job run — {day}", ""]
    for k, v in summary.items():
        lines.append(f"- **{k}**: {v}")
    lines += ["", "## Packets awaiting approval", ""]
    if not packets:
        lines.append("None today.")
    for p in packets:
        j = p["job"]
        lines.append(
            f"- [{j['company']} — {j['title']}]({j['url']}) "
            f"({j['location']}, score {j['score']}, "
            f"ask ${p['answers']['salary_ask']:,}) "
            f"approve with: `python daily_run.py approve {p['packet_id']}`")
    lines += ["", "Dry-run/approval mode: nothing was submitted unless "
              "--submit-approved --enable-submissions were both passed."]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    csv_path = report_dir / f"daily-{day}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["packet_id", "company", "title", "location", "url",
                    "score", "salary_ask", "state"])
        for p in packets:
            j = p["job"]
            w.writerow([p["packet_id"], j["company"], j["title"], j["location"],
                        j["url"], j["score"], p["answers"]["salary_ask"],
                        p["state"]])
    return path


# ------------------------------------------------------------------ popup
def write_html_report(report_dir: Path, summary: dict,
                      packets: list[dict]) -> Path:
    """Self-contained HTML twin of the markdown report, for --popup."""
    import html as _h
    report_dir.mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = "".join(
        f"<tr><td><a href='{_h.escape(p['job']['url'] or '')}'>"
        f"{_h.escape(p['job']['company'])} — {_h.escape(p['job']['title'])}</a></td>"
        f"<td>{_h.escape(str(p['job']['location']))}</td>"
        f"<td>{p['job']['score']}</td>"
        f"<td>${p['answers']['salary_ask']:,}</td>"
        f"<td>{_h.escape(p['state'])}</td></tr>" for p in packets)
    subs = summary.get("submissions") or []
    sub_rows = "".join(
        f"<li>{_h.escape(r['company'])}: <b>{_h.escape(r['status'])}</b> "
        f"{_h.escape(r['detail'])}</li>" for r in subs)
    stats = summary.get("stats") or {}
    cards = "".join(
        f"<div class='card'><div class='num'>{stats.get(k, 0):,}</div>"
        f"<div class='lbl'>{label}</div></div>"
        for k, label in (("jobs_in_database", "jobs tracked"),
                         ("boards", "boards scanning"),
                         ("employers", "employers"),
                         ("submitted", "applications submitted"),
                         ("approved", "queued to submit"),
                         ("total_packets", "packets created")))
    trend = "".join(
        f"<tr><td>{r[0]}</td><td>{r[1]:,}</td><td>+{r[2]:,}</td>"
        f"<td>{r[3]}</td><td>{r[4]}</td></tr>"
        for r in stats.get("trend", []))
    body = f"""<!doctype html><meta charset='utf-8'>
<title>Daily job run {day}</title>
<style>body{{font-family:Segoe UI,system-ui,sans-serif;margin:2rem;max-width:60rem}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ccc;
padding:.4rem;text-align:left}}
.cards{{display:flex;gap:1rem;flex-wrap:wrap;margin:1rem 0}}
.card{{border:1px solid #ccc;border-radius:.6rem;padding:.8rem 1.2rem;min-width:8rem}}
.num{{font-size:2rem;font-weight:700}}.lbl{{color:#666;font-size:.85rem}}</style>
<h1>Daily job run — {day}</h1>
<div class='cards'>{cards}</div>
<p>{summary.get('jobs_in_database','?')} jobs in database ({summary.get('new_today','?')} new today) · {summary.get('eligible','?')} eligible ·
{summary.get('packets_created','?')} new packets · mode: {_h.escape(str(summary.get('mode','')))}</p>
<table><tr><th>Role</th><th>Location</th><th>Score</th><th>Ask</th><th>State</th></tr>
{rows or '<tr><td colspan=5>No new packets today.</td></tr>'}</table>
{f'<h2>Submissions</h2><ul>{sub_rows}</ul>' if subs else ''}
{f'<h2>Trend</h2><table><tr><th>Day</th><th>Jobs tracked</th><th>New</th><th>Eligible</th><th>Packets</th></tr>{trend}</table>' if trend else ''}
<p>Full detail: daily-{day}.md · running tracker: job_tracker.xlsx (same folder)</p>"""
    path = report_dir / f"daily-{day}.html"
    path.write_text(body, encoding="utf-8")
    return path


def popup(summary: dict, packets: list[dict], report_dir: Path) -> None:
    """Open the HTML report and fire a Windows toast. Best-effort."""
    import subprocess
    import webbrowser
    html_path = write_html_report(report_dir, summary, packets)
    try:
        webbrowser.open(html_path.as_uri())
    except Exception:
        pass
    if sys.platform == "win32":
        msg = (f"{summary.get('packets_created', 0)} new packets, "
               f"{summary.get('eligible', 0)} eligible, "
               f"{summary.get('new_today', 0)} new today.")
        ps = ("[Windows.UI.Notifications.ToastNotificationManager, "
              "Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null; "
              "$t=[Windows.UI.Notifications.ToastNotificationManager]::"
              "GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
              "$x=$t.GetElementsByTagName('text'); "
              "$x.Item(0).AppendChild($t.CreateTextNode('Job Search MVP — daily run done')) | Out-Null; "
              f"$x.Item(1).AppendChild($t.CreateTextNode('{msg}')) | Out-Null; "
              "[Windows.UI.Notifications.ToastNotificationManager]::"
              "CreateToastNotifier('Job Search MVP').Show("
              "[Windows.UI.Notifications.ToastNotification]::new($t))")
        try:
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except Exception:
            pass


def purge_ineligible(c, profile: dict, report_dir: Path) -> list[dict]:
    """Re-check approved/awaiting packets against current eligibility
    (e.g. after the US-only gate landed); reject + dequeue bad ones so
    they are never submitted. Returns purged list."""
    setup_packets(c)
    purged = []
    for row in c.execute(
            "SELECT packet_json FROM application_packets "
            "WHERE state IN ('approved','awaiting_approval')"):
        packet = json.loads(row[0])
        job = dict(packet["job"])
        job.setdefault("description", "")
        job["availability"] = "open"
        ok, reasons = eligibility(job, profile)
        if ok:
            continue
        with c:
            c.execute("UPDATE application_packets SET state='rejected' "
                      "WHERE packet_id=?", (packet["packet_id"],))
        handoff = report_dir / "handoff" / f"{packet['packet_id']}.json"
        handoff.unlink(missing_ok=True)
        purged.append({"packet_id": packet["packet_id"],
                       "company": job.get("company"),
                       "title": job.get("title"),
                       "location": job.get("location"),
                       "reasons": reasons})
    return purged


def export_workbook(c, report_dir: Path, summary: dict) -> str:
    """Running tracker workbook: Applications + Daily stats + Eligible now.
    Regenerated each run from the DB, so it is always the full history."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError:
        return ""
    setup_packets(c)
    c.execute("""CREATE TABLE IF NOT EXISTS daily_stats(
        day TEXT PRIMARY KEY, jobs_in_database INTEGER, new_today INTEGER,
        eligible INTEGER, packets_created INTEGER, auto_approved INTEGER,
        purged INTEGER)""")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with c:
        c.execute("INSERT OR REPLACE INTO daily_stats VALUES(?,?,?,?,?,?,?)",
                  (day, summary.get("jobs_in_database"), summary.get("new_today"),
                   summary.get("eligible"), summary.get("packets_created"),
                   summary.get("auto_approved", 0),
                   len(summary.get("purged_ineligible", []))))
    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    ws.append(["packet_id", "created", "company", "title", "location",
               "score", "salary_ask", "state", "url"])
    for row in c.execute(
            "SELECT packet_json, state FROM application_packets "
            "ORDER BY created"):
        packet = json.loads(row[0])
        j = packet["job"]
        ws.append([packet["packet_id"], packet["created"], j.get("company"),
                   j.get("title"), j.get("location"), j.get("score"),
                   packet["answers"].get("salary_ask"), row[1], j.get("url")])
        if j.get("url"):
            cell = ws.cell(ws.max_row, 9)
            cell.hyperlink = j["url"]
            cell.style = "Hyperlink"
    ws2 = wb.create_sheet("Daily stats")
    ws2.append(["day", "jobs_in_database", "new_today", "eligible",
                "packets_created", "auto_approved", "purged"])
    for row in c.execute("SELECT * FROM daily_stats ORDER BY day"):
        ws2.append(list(row))
    ws3 = wb.create_sheet("Summary")
    states = dict(c.execute(
        "SELECT state, COUNT(*) FROM application_packets GROUP BY state"))
    ws3.append(["metric", "count"])
    for k in ("awaiting_approval", "approved", "submitted", "rejected"):
        ws3.append([k, states.get(k, 0)])
    ws3.append(["total packets", sum(states.values())])
    for sheet in (ws, ws2, ws3):
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    for col, width in zip("ABCDEFGHI", (18, 22, 24, 44, 20, 8, 12, 16, 60)):
        ws.column_dimensions[col].width = width
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "job_tracker.xlsx"
    wb.save(path)
    try:
        boards = c.execute(
            "SELECT COUNT(*) FROM employers WHERE source != 'manual'"
        ).fetchone()[0]
        employers = c.execute("SELECT COUNT(*) FROM employers").fetchone()[0]
    except Exception:
        boards = employers = 0
    summary["stats"] = {
        "jobs_in_database": summary.get("jobs_in_database", 0),
        "boards": boards, "employers": employers,
        "submitted": states.get("submitted", 0),
        "approved": states.get("approved", 0),
        "total_packets": sum(states.values()),
        "trend": [list(r) for r in c.execute(
            "SELECT day, jobs_in_database, new_today, eligible, "
            "packets_created FROM daily_stats ORDER BY day DESC LIMIT 14"
        )][::-1],
    }
    return str(path)


# ------------------------------------------------------------------- main
def daily_cycle(c, profile: dict, *, min_score: int, limit: int,
                report_dir: Path) -> dict:
    from discovery import unified
    from integrations import setup
    setup(c)
    setup_packets(c)
    jobs = unified(c, 30, min_score)
    eligible, skipped = [], []
    for j in jobs:
        if not j.get("eligible"):
            continue
        ok, reasons = eligibility(j, profile)
        (eligible if ok else skipped).append((j, reasons))
    eligible.sort(key=lambda jr: jr[0].get("score", 0), reverse=True)
    seen_roles, unique_eligible = set(), []
    for job, reasons in eligible:
        role = ((job.get("company") or "").lower(),
                re.sub(r"\s+", " ", (job.get("title") or "").lower()).strip())
        if role in seen_roles:
            continue
        seen_roles.add(role)
        unique_eligible.append((job, reasons))
    packets, deduped = [], 0
    for job, _ in unique_eligible[:limit]:
        packet = build_packet(job, profile)
        if save_packet(c, packet):
            packets.append(packet)
        else:
            deduped += 1
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    summary = {
        "jobs_in_database": len(jobs),
        "new_today": sum(1 for j in jobs
                         if str(j.get("imported") or "").startswith(today)),
        "eligible": len(unique_eligible),
        "skipped_ineligible": len(skipped),
        "packets_created": len(packets),
        "deduped_already_packeted": deduped,
        "mode": "dry-run/approval (no submissions)",
    }
    summary["report"] = str(write_report(report_dir, summary, packets))
    summary["_packets"] = packets
    return summary


def approve(c, pid: str) -> bool:
    setup_packets(c)
    row = c.execute("SELECT packet_json FROM application_packets WHERE packet_id=?",
                    (pid,)).fetchone()
    if not row:
        return False
    packet = json.loads(row[0])
    packet["state"] = "approved"
    with c:
        c.execute("UPDATE application_packets SET state='approved', packet_json=? "
                  "WHERE packet_id=?", (json.dumps(packet), pid))
    return True


def auto_approve_new(c, packets: list[dict]) -> int:
    """--auto: approve new packets AND any still awaiting approval from
    earlier dry runs (all already gated by eligibility + score + limit).
    Approved packets are merged into `packets` for the report/popup."""
    setup_packets(c)
    seen = {p["packet_id"] for p in packets}
    n = 0
    for row in c.execute(
            "SELECT packet_json FROM application_packets "
            "WHERE state='awaiting_approval'"):
        packet = json.loads(row[0])
        if approve(c, packet["packet_id"]):
            packet["state"] = "approved"
            n += 1
            if packet["packet_id"] not in seen:
                packets.append(packet)
    for p in packets:
        if p["state"] == "awaiting_approval":
            p["state"] = "approved"
    return n


def submit_approved(c, *, enable: bool, report_dir: Path) -> list[dict]:
    from submitter import DryRunSubmitter, PacketSubmitter, PlaywrightSubmitter
    setup_packets(c)
    results = []
    for row in c.execute(
            "SELECT packet_json FROM application_packets WHERE state='approved'"):
        packet = json.loads(row[0])
        if not enable:
            result = DryRunSubmitter().submit(packet)
        else:
            result = PlaywrightSubmitter(enable_submissions=True).submit(packet)
            if result.status == "blocked" and "not installed" in result.detail:
                result = PacketSubmitter(report_dir / "handoff").submit(packet)
        if result.status == "submitted":
            with c:
                c.execute("UPDATE application_packets SET state='submitted' "
                          "WHERE packet_id=?", (packet["packet_id"],))
                key = packet["job"].get("key", "")
                if key.startswith("career:"):
                    c.execute("UPDATE jobs SET status='submitted' WHERE id=?",
                              (int(key.split(":", 1)[1]),))
        results.append({"packet_id": packet["packet_id"],
                        "company": packet["job"]["company"],
                        "status": result.status, "detail": result.detail})
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", nargs="?", choices=["approve"])
    ap.add_argument("packet_id", nargs="?")
    ap.add_argument("--skip-scan", action="store_true")
    ap.add_argument("--sample", action="store_true",
                    help="seed sample jobs (demo/testing)")
    ap.add_argument("--min-score", type=int, default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--report-dir", default=str(ROOT / "reports"))
    ap.add_argument("--submit-approved", action="store_true")
    ap.add_argument("--enable-submissions", action="store_true",
                    help="REQUIRED with --submit-approved to actually submit")
    ap.add_argument("--auto", action="store_true",
                    help="hands-off: auto-approve new packets and submit them "
                         "(implies --submit-approved --enable-submissions)")
    ap.add_argument("--popup", action="store_true",
                    help="open the HTML daily report + Windows toast when done")
    ap.add_argument("--workers", type=int, default=8,
                    help="parallel board-scan workers (default 8)")
    a = ap.parse_args(argv)

    from jobsearch import db
    profile = load_profile()
    report_dir = Path(a.report_dir)
    c = db()
    try:
        if a.command == "approve":
            if not a.packet_id:
                ap.error("approve needs a packet_id")
            print("Approved" if approve(c, a.packet_id) else "Unknown packet_id")
            return 0
        if a.sample:
            seed_sample(c)
        notes = [] if (a.skip_scan or a.sample) else run_scan(a.workers)
        summary = daily_cycle(
            c, profile,
            min_score=a.min_score or profile["rules"]["min_score"],
            limit=a.limit or profile["rules"]["max_applications_per_day"],
            report_dir=report_dir)
        summary["scan_notes"] = notes
        packets = summary.pop("_packets", [])
        if a.auto:
            summary["purged_ineligible"] = purge_ineligible(
                c, profile, report_dir)
            packets = [p for p in packets if p["packet_id"] not in
                       {x["packet_id"]
                        for x in summary["purged_ineligible"]}]
            summary["auto_approved"] = auto_approve_new(c, packets)
            summary["mode"] = "auto (hands-off submissions enabled)"
        if a.submit_approved or a.auto:
            summary["submissions"] = submit_approved(
                c, enable=a.enable_submissions or a.auto,
                report_dir=report_dir)
            if not (a.enable_submissions or a.auto):
                summary["submissions_note"] = (
                    "dry-run only; pass --enable-submissions to really submit")
        if "purged_ineligible" not in summary:
            summary["purged_ineligible"] = purge_ineligible(
                c, profile, report_dir)
            packets = [p for p in packets if p["packet_id"] not in
                       {x["packet_id"]
                        for x in summary["purged_ineligible"]}]
        summary["workbook"] = export_workbook(c, report_dir, summary)
        if a.popup:
            popup(summary, packets, report_dir)
        print(json.dumps(summary, indent=2))
        return 0
    finally:
        c.close()


if __name__ == "__main__":
    raise SystemExit(main())
