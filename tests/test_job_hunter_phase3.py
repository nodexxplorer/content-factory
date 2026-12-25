import os; os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from job_hunter import drafts, notify, store
from job_hunter.matching import score_job
from job_hunter.models import Job
from job_hunter.profile import load_profile
from job_hunter.runner import add_drafts

PROFILE = load_profile()
JOB = Job(source="t", title="Junior React Developer", company="Acme", url="https://acme.io/jobs/1",
          location="Worldwide", remote=True, description="React and TypeScript")
GH = PROFILE["links"]["github"]
RESEARCH = {"summary": "Acme builds logistics dashboards.", "why_apply": "Small team.", "requirements": ["React"],
            "contact_name": "Jane Doe", "legitimacy": "ok", "flags": []}

GOOD = {
    "linkedin_note": "Hi Jane, I saw Acme's junior React role. I build full-stack apps and would love to connect.",
    "linkedin_dm": f"Hi Jane, Acme's logistics dashboards caught my eye. I built ACES Zone, a TypeScript platform with OAuth login. Is the role still open? {JOB.url}",
    "email_subject": "Junior React Developer: ACES Zone and clipX builder",
    "email_body": f"Hi Jane,\n\nAcme's logistics dashboards are the kind of product I like building for. I recently built ACES Zone with a TypeScript frontend. Role: {JOB.url}\nMy work: {GH}\n\nCould we talk for 15 minutes?\n\nFortune Divinewill",
    "follow_up": "Hi Jane, following up on my note about the React role. Still keen to chat if it is open.",
}


def client_returning(*replies):
    it = iter(replies)
    return NS(models=NS(generate_content=lambda model, contents, config: NS(text=json.dumps(next(it)))))


class TestCheckDraft(unittest.TestCase):
    def test_good_draft_passes(self):
        self.assertEqual(drafts.check_draft(GOOD, JOB, PROFILE), [])

    def test_each_hard_rule(self):
        cases = {
            "linkedin_note": ("x" * 201, "limit"),
            "linkedin_dm": (GOOD["linkedin_dm"] + " [Name]", "placeholder"),
            "email_body": (GOOD["email_body"] + " I have 5 years of experience.", "years"),
            "follow_up": ("Hi, I am so passionate about this. " + GOOD["follow_up"], "passionate"),
        }
        for key, (val, word) in cases.items():
            probs = drafts.check_draft({**GOOD, key: val}, JOB, PROFILE)
            self.assertTrue(any(word in p for p in probs), (key, probs))

    def test_invented_link_rejected(self):
        d = {**GOOD, "email_body": GOOD["email_body"] + " See https://fake-portfolio.dev"}
        self.assertTrue(any("not allowed" in p for p in drafts.check_draft(d, JOB, PROFILE)))

    def test_job_link_required_in_dm_and_email(self):
        d = {**GOOD, "linkedin_dm": "Hi Jane, is the role open?"}
        self.assertTrue(any("job link" in p for p in drafts.check_draft(d, JOB, PROFILE)))

    def test_note_cannot_have_link(self):
        d = {**GOOD, "linkedin_note": f"Hi, see {JOB.url}"}
        self.assertTrue(any("must not have a link" in p for p in drafts.check_draft(d, JOB, PROFILE)))


class TestWriteDrafts(unittest.TestCase):
    def test_accepts_good_and_replaces_em_dashes(self):
        dashed = {**GOOD, "follow_up": "Hi Jane \u2014 following up on the React role."}
        out, problems = drafts.write_drafts(client_returning(dashed), ["m"], JOB, RESEARCH, PROFILE)
        self.assertEqual(problems, [])
        self.assertNotIn("\u2014", out["follow_up"])
        self.assertEqual(set(out), set(drafts.LIMITS))

    def test_retries_once_then_succeeds(self):
        bad = {**GOOD, "linkedin_note": "x" * 300}
        out, problems = drafts.write_drafts(client_returning(bad, GOOD), ["m"], JOB, RESEARCH, PROFILE)
        self.assertIsNotNone(out)

    def test_gives_up_after_second_failure(self):
        bad = {**GOOD, "email_body": "no links at all"}
        out, problems = drafts.write_drafts(client_returning(bad, bad), ["m"], JOB, RESEARCH, PROFILE)
        self.assertIsNone(out)
        self.assertTrue(problems)

    def test_gemini_failure_returns_none(self):
        c = NS(models=NS(generate_content=MagicMock(side_effect=RuntimeError("quota"))))
        out, problems = drafts.write_drafts(c, ["m"], JOB, RESEARCH, PROFILE)
        self.assertIsNone(out)

    def test_outreach_email_signature_added_from_env(self):
        with patch.dict("os.environ", {"OUTREACH_EMAIL": "me@example.com"}):
            out, _ = drafts.write_drafts(client_returning(GOOD), ["m"], JOB, RESEARCH, PROFILE)
        self.assertTrue(out["email_body"].endswith("me@example.com"))

    def test_prompt_contains_only_profile_facts_and_no_email(self):
        seen = {}
        def gen(model, contents, config):
            seen["p"] = contents
            return NS(text=json.dumps(GOOD))
        with patch.dict("os.environ", {"OUTREACH_EMAIL": "me@example.com"}):
            drafts.write_drafts(NS(models=NS(generate_content=gen)), ["m"], JOB, RESEARCH, PROFILE)
        self.assertIn("ACES Zone", seen["p"])
        self.assertNotIn("me@example.com", seen["p"])


class TestStoreAndRunner(unittest.TestCase):
    def test_drafted_row(self):
        a = score_job(JOB, PROFILE)
        row = dict(zip(store.LEAD_HEADERS, store.lead_row(JOB, a, {"research": RESEARCH, "drafts": GOOD, "link_note": "ok"})))
        self.assertEqual(row["Status"], "Drafted")
        self.assertEqual(row["LinkedIn_Note"], GOOD["linkedin_note"])
        self.assertEqual(row["Follow_Up_Message"], GOOD["follow_up"])

    def test_failed_draft_stays_new_with_reason_in_notes(self):
        a = score_job(JOB, PROFILE)
        row = dict(zip(store.LEAD_HEADERS, store.lead_row(JOB, a, {"draft_problems": ["email_body is too long"]})))
        self.assertEqual(row["Status"], "New")
        self.assertIn("Draft not written", row["Notes"])

    def test_add_drafts(self):
        leads = [(JOB, score_job(JOB, PROFILE), {"research": RESEARCH})]
        add_drafts(leads, lambda j, r: (GOOD, []))
        self.assertEqual(leads[0][2]["drafts"], GOOD)


class TestNotify(unittest.TestCase):
    def _leads(self, n):
        out = []
        for i in range(n):
            j = Job(source="t", title=f"Role <{i}>", company="A&B", url=f"https://a.io/{i}", description="")
            a = score_job(Job(**{**j.model_dump(), "title": "Junior React Developer", "description": "React TypeScript"}), PROFILE)
            out.append((j, a, {"research": RESEARCH, "drafts": GOOD}))
        return out

    def test_escapes_html_and_includes_strong_dm(self):
        msgs = notify.build_messages(self._leads(1))
        self.assertIn("Role &lt;0&gt; at A&amp;B", msgs[0])
        self.assertIn("Nothing has been sent", msgs[-1])

    def test_long_digest_is_split_under_limit(self):
        msgs = notify.build_messages(self._leads(10))
        self.assertTrue(all(len(m) <= 4096 for m in msgs))

    def test_skipped_without_token(self):
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}):
            self.assertFalse(notify.send_digest(self._leads(1)))
            self.assertFalse(notify.send_alert("x"))

    def test_posts_when_configured(self):
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "c"}), \
             patch("job_hunter.notify.requests.post", return_value=NS(ok=True, status_code=200)) as post:
            self.assertTrue(notify.send_digest(self._leads(1)))
        self.assertEqual(post.call_args[1]["json"]["parse_mode"], "HTML")


if __name__ == "__main__":
    unittest.main()
