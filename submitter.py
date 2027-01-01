"""Pluggable application submission.

Safety model:
- DryRunSubmitter (default) never touches the network; it records what
  *would* be submitted.
- PacketSubmitter writes an agent-handoff packet (the honest default for
  sites that need a human/agent in a real browser).
- PlaywrightSubmitter optionally fills Greenhouse/Lever/Ashby forms with
  Playwright if installed. It fills only fields it can identify with
  confidence from the approved packet, stops on CAPTCHA / MFA / unknown
  required questions, and clicks Submit only when constructed with
  enable_submissions=True AND the packet state is 'approved'.

No CAPTCHA bypass, no credential handling, no rate-limit evasion.
Respect each site's terms; automated submission may be restricted by
some employers/ATS providers -- when in doubt, use packet mode.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SubmitResult:
    status: str  # dry_run | queued | filled_not_submitted | submitted | blocked
    detail: str
    confirmation: str = ""


class Submitter:
    name = "base"

    def submit(self, packet: dict) -> SubmitResult:  # pragma: no cover
        raise NotImplementedError


class DryRunSubmitter(Submitter):
    name = "dry-run"

    def submit(self, packet: dict) -> SubmitResult:
        job = packet["job"]
        return SubmitResult(
            "dry_run",
            f"Would submit to {job['company']} - {job['title']} ({job['url']}) "
            f"with salary ask {packet['answers'].get('salary_ask')}. No network used.",
        )


class PacketSubmitter(Submitter):
    """Queue a packet file for a human or browser agent to submit."""

    name = "packet"

    def __init__(self, out_dir: str | Path):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def submit(self, packet: dict) -> SubmitResult:
        path = self.out_dir / f"{packet['packet_id']}.json"
        path.write_text(json.dumps(packet, indent=2), encoding="utf-8")
        return SubmitResult("queued", f"Packet queued for handoff: {path}")


# Field label fragments -> packet answer keys, shared across ATS forms.
FIELD_MAP = {
    "first name": "first_name",
    "last name": "last_name",
    "full name": "full_name",
    "email": "email",
    "phone": "phone",
    "linkedin": "linkedin",
    "github": "github",
    "portfolio": "portfolio",
    "website": "portfolio",
    "salary": "salary_ask",
    "compensation": "salary_ask",
    "relocat": "relocation",
    "authorized to work": "work_authorization",
    "sponsorship": "sponsorship",
    "cover letter": "cover_letter",
}

BLOCKERS = ("captcha", "verify you are human", "two-factor", "verification code")


class PlaywrightSubmitter(Submitter):
    """Best-effort form fill for Greenhouse / Lever / Ashby.

    Requires: pip install playwright && playwright install chromium
    Untested against live boards in CI; run headed first and review.
    """

    name = "playwright"

    def __init__(self, enable_submissions: bool = False, headless: bool = False,
                 resume_path: str | None = None):
        self.enable_submissions = enable_submissions
        self.headless = headless
        self.resume_path = resume_path

    def submit(self, packet: dict) -> SubmitResult:
        if packet.get("state") != "approved":
            return SubmitResult("blocked", "Packet is not approved; refusing to submit.")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return SubmitResult(
                "blocked",
                "Playwright not installed (pip install playwright && "
                "playwright install chromium). Packet left for handoff.",
            )
        answers = packet["answers"]
        url = packet["job"]["url"]
        filled, unknown_required = [], []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=self.headless)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            text = page.inner_text("body").lower()
            if any(b in text for b in BLOCKERS):
                browser.close()
                return SubmitResult("blocked", "CAPTCHA/MFA detected; stopped for human.")
            for el in page.query_selector_all("input, textarea, select"):
                label = " ".join(filter(None, [
                    el.get_attribute("aria-label") or "",
                    el.get_attribute("name") or "",
                    el.get_attribute("placeholder") or "",
                    el.get_attribute("id") or "",
                ])).lower()
                key = next((v for frag, v in FIELD_MAP.items() if frag in label), None)
                required = el.get_attribute("required") is not None or \
                    el.get_attribute("aria-required") == "true"
                if key and answers.get(key):
                    try:
                        if (el.get_attribute("type") or "") == "file":
                            continue
                        el.fill(str(answers[key]))
                        filled.append(key)
                    except Exception:
                        if required:
                            unknown_required.append(label[:60])
                elif required and (el.input_value() if el.evaluate(
                        "e => e.tagName !== 'SELECT'") else "") == "":
                    unknown_required.append(label[:60] or "(unlabeled required field)")
            if self.resume_path:
                for el in page.query_selector_all("input[type=file]"):
                    try:
                        el.set_input_files(self.resume_path)
                        filled.append("resume")
                        break
                    except Exception:
                        pass
            if unknown_required:
                browser.close()
                return SubmitResult(
                    "blocked",
                    f"Filled {sorted(set(filled))}; stopped on unknown required "
                    f"fields: {unknown_required[:8]}. Human review needed.",
                )
            if not self.enable_submissions:
                browser.close()
                return SubmitResult(
                    "filled_not_submitted",
                    f"Filled {sorted(set(filled))}; submit NOT clicked "
                    "(enable_submissions=False).",
                )
            for btn in page.query_selector_all("button, input[type=submit]"):
                label = (btn.inner_text() if btn.evaluate(
                    "e => e.tagName === 'BUTTON'") else
                    btn.get_attribute("value") or "").lower()
                if "submit" in label or "apply" in label:
                    btn.click()
                    page.wait_for_timeout(4000)
                    confirmation = page.inner_text("body")[:500]
                    browser.close()
                    return SubmitResult("submitted",
                                        f"Filled {sorted(set(filled))}; submit clicked.",
                                        confirmation)
            browser.close()
            return SubmitResult("blocked", "No submit button found; human review needed.")
