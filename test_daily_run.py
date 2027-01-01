import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import daily_run
import jobsearch
from submitter import DryRunSubmitter, PacketSubmitter, PlaywrightSubmitter

PROFILE = {
    "skills": ["Python", "SQL"],
    "rules": dict(daily_run.DEFAULT_RULES),
    "applicant": {"full_name": "Test Person", "email": "t@example.com",
                  "needs_sponsorship": False, "summary": "Tester."},
    "experience": [{"title": "Dev", "organization": "Org",
                    "dates": "2026", "summary": "Built things."}],
}


def job(**kw):
    base = dict(key="career:1", company="Acme", title="Junior Software Developer",
                location="Austin, TX", url="https://example.com/jobs/1",
                source="greenhouse", score=90, reason="Role",
                description="Python SQL. $80k-$100k.",
                availability="open", previously_applied=False)
    base.update(kw)
    return base


class SalaryTests(unittest.TestCase):
    def test_range_floor_plus_2k(self):
        self.assertEqual(daily_run.salary_ask(job(), PROFILE), 82000)

    def test_default_floor(self):
        self.assertEqual(
            daily_run.salary_ask(job(description="Python"), PROFILE), 72000)

    def test_low_range_clamped_to_floor(self):
        self.assertEqual(
            daily_run.salary_ask(job(description="$60k-$70k"), PROFILE), 72000)

    def test_parse_full_numbers(self):
        self.assertEqual(
            daily_run.parse_salary_range("$70,000 - $90,000"), (70000, 90000))


class EligibilityTests(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(daily_run.eligibility(job(), PROFILE)[0])

    def test_previously_applied_deduped(self):
        ok, reasons = daily_run.eligibility(job(previously_applied=True), PROFILE)
        self.assertFalse(ok)
        self.assertIn("previously applied (dedupe)", reasons)

    def test_experience_cap(self):
        ok, _ = daily_run.eligibility(
            job(description="Python. 5+ years required."), PROFILE)
        self.assertFalse(ok)

    def test_internship(self):
        ok, _ = daily_run.eligibility(job(title="Software Intern"), PROFILE)
        self.assertFalse(ok)


class PacketTests(unittest.TestCase):
    def test_packet_answers(self):
        p = daily_run.build_packet(job(), PROFILE)
        self.assertEqual(p["state"], "awaiting_approval")
        self.assertEqual(p["answers"]["salary_ask"], 82000)
        self.assertEqual(p["answers"]["email"], "t@example.com")
        self.assertIn("Acme", p["answers"]["cover_letter"])

    def test_dry_run_submitter_no_network(self):
        p = daily_run.build_packet(job(), PROFILE)
        self.assertEqual(DryRunSubmitter().submit(p).status, "dry_run")

    def test_playwright_refuses_unapproved(self):
        p = daily_run.build_packet(job(), PROFILE)
        result = PlaywrightSubmitter(enable_submissions=True).submit(p)
        self.assertEqual(result.status, "blocked")

    def test_packet_submitter_writes_handoff(self):
        with tempfile.TemporaryDirectory() as d:
            p = daily_run.build_packet(job(), PROFILE)
            result = PacketSubmitter(d).submit(p)
            self.assertEqual(result.status, "queued")
            self.assertTrue((Path(d) / f"{p['packet_id']}.json").exists())


class DailyCycleTests(unittest.TestCase):
    def test_sample_cycle_and_dedupe(self):
        with tempfile.TemporaryDirectory() as d, \
                patch.object(jobsearch, "ROOT", Path(d)), \
                patch.object(daily_run, "ROOT", Path(d)):
            # profile.json needed by integrations.current_profile
            (Path(d) / "profile.json").write_text(json.dumps({
                "skills": ["Python", "SQL", "Git", "Java", "PostgreSQL", "Linux"],
                "role_keywords": ["software", "developer", "engineer"],
                "excluded_titles": ["senior", "intern"],
                "excluded_locations": []}))
            with closing(jobsearch.db()) as c:
                from integrations import setup
                setup(c)
                daily_run.seed_sample(c)
                summary = daily_run.daily_cycle(
                    c, PROFILE, min_score=55, limit=10,
                    report_dir=Path(d) / "reports")
                self.assertEqual(summary["packets_created"], 2)
                self.assertTrue(Path(summary["report"]).exists())
                # second run: everything deduped, no new packets
                summary2 = daily_run.daily_cycle(
                    c, PROFILE, min_score=55, limit=10,
                    report_dir=Path(d) / "reports")
                self.assertEqual(summary2["packets_created"], 0)
                self.assertEqual(summary2["deduped_already_packeted"], 2)
                # approve + dry-run submit
                pid = c.execute(
                    "SELECT packet_id FROM application_packets LIMIT 1"
                ).fetchone()[0]
                self.assertTrue(daily_run.approve(c, pid))
                results = daily_run.submit_approved(
                    c, enable=False, report_dir=Path(d) / "reports")
                self.assertEqual(results[0]["status"], "dry_run")


if __name__ == "__main__":
    unittest.main()
