import os; os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

from job_hunter import legitimacy, research, store, web_search
from job_hunter.gemini_util import ask_json, parse_json_block
from job_hunter.matching import score_job
from job_hunter.models import Job
from job_hunter.profile import load_profile
from job_hunter.runner import finalize_leads
from job_hunter.verify import check_listing

PROFILE = load_profile()


def J(title="Junior React Developer", company="Acme", url="https://acme.io/jobs/1", desc="React and TypeScript"):
    return Job(source="t", title=title, company=company, url=url, location="Worldwide", remote=True, description=desc)


def fetcher(status=200, text="Acme is hiring a Junior React Developer", url="https://acme.io/jobs/1?utm=x"):
    return lambda u: (status, url, text)


class TestJson(unittest.TestCase):
    def test_parse_with_fences_and_noise(self):
        self.assertEqual(parse_json_block('Sure!\n```json\n[{"a": 1}]\n```', "array"), [{"a": 1}])
        self.assertEqual(parse_json_block('{"a": 1} trailing', "object"), {"a": 1})
        self.assertIsNone(parse_json_block("no json here", "array"))
        self.assertIsNone(parse_json_block("[broken", "array"))

    def test_ask_json_falls_to_second_model_and_never_raises(self):
        calls = []
        def gen(model, contents, config):
            calls.append(model)
            if model == "m1":
                raise RuntimeError("boom")
            return NS(text='{"ok": true}')
        client = NS(models=NS(generate_content=gen))
        self.assertEqual(ask_json(client, ["m1", "m2"], "p"), {"ok": True})
        self.assertEqual(calls, ["m1", "m2"])
        bad = NS(models=NS(generate_content=MagicMock(side_effect=RuntimeError("x"))))
        self.assertIsNone(ask_json(bad, ["m1", "m2"], "p"))


class TestVerify(unittest.TestCase):
    def test_ok_and_url_cleaned(self):
        j = J()
        state, note, text = check_listing(j, fetcher())
        self.assertEqual(state, "ok")
        self.assertEqual(j.url, "https://acme.io/jobs/1")
        self.assertIn("Junior", text)

    def test_dead_cases(self):
        self.assertEqual(check_listing(J(), fetcher(status=404))[0], "dead")
        self.assertEqual(check_listing(J(), fetcher(text="Sorry, this job is closed."))[0], "dead")
        self.assertEqual(check_listing(J(), fetcher(text="Welcome to our cooking blog about pasta recipes"))[0], "dead")

    def test_blocked_site_is_unverified_not_dead(self):
        self.assertEqual(check_listing(J(), fetcher(status=999))[0], "unverified")

    def test_network_error_is_unverified(self):
        def boom(u):
            raise ConnectionError("down")
        self.assertEqual(check_listing(J(), boom)[0], "unverified")


class TestLegitimacy(unittest.TestCase):
    def test_fee_is_rejected(self):
        r, n = legitimacy.check("A small registration fee is required before your interview.")
        self.assertTrue(r)

    def test_normal_posting_clean_and_notes(self):
        self.assertEqual(legitimacy.check("We build React apps. Apply on our site."), ([], []))
        r, n = legitimacy.check("Send CV to hr.acme@gmail.com")
        self.assertEqual(r, [])
        self.assertTrue(n)


class TestResearchCleaning(unittest.TestCase):
    RAW = {"company_summary": "They build X.", "why_apply": "Good team.", "requirements": ["React"],
           "match_notes": "ACES Zone fits.", "legitimacy": "ok", "red_flags": [],
           "contact_name": "Jane Doe", "contact_email": "careers@acme.io", "contact_url": "https://linkedin.com/in/jane"}

    def test_contacts_kept_only_when_in_posting(self):
        j = J(desc="Send your CV to careers@acme.io. Contact Jane Doe.")
        out = research.clean_research(dict(self.RAW), j, "")
        self.assertEqual((out["contact_email"], out["contact_name"], out["contact_url"]), ("careers@acme.io", "Jane Doe", ""))

    def test_invented_contacts_dropped(self):
        out = research.clean_research(dict(self.RAW), J(desc="No contact info here."), "")
        self.assertEqual((out["contact_email"], out["contact_name"], out["contact_url"]), ("", "", ""))

    def test_scam_text_forces_suspicious(self):
        out = research.clean_research(dict(self.RAW), J(desc="Pay a training fee to start."), "")
        self.assertEqual(out["legitimacy"], "suspicious")

    def test_bad_verdict_defaults_unclear(self):
        out = research.clean_research({**self.RAW, "legitimacy": "maybe"}, J(), "")
        self.assertEqual(out["legitimacy"], "unclear")


class TestWebSearch(unittest.TestCase):
    def test_pick_queries_rotates(self):
        a = web_search.pick_queries(3, datetime(2026, 12, 17, 7, tzinfo=timezone.utc))
        b = web_search.pick_queries(3, datetime(2026, 12, 17, 15, tzinfo=timezone.utc))
        self.assertEqual(len(a), 3)
        self.assertNotEqual(a, b)

    def test_discover_parses_and_skips_junk_items(self):
        reply = '[{"title":"Junior Dev","company":"Z","url":"https://z.com/j","remote":true,"posted":"2026-12-15"},' \
                '{"title":"No link","company":"Y","url":""}, "junk"]'
        client = NS(models=NS(generate_content=lambda model, contents, config: NS(text=reply)))
        jobs, errors = web_search.discover_with_gemini(client, ["m"], n_queries=1)
        self.assertEqual([j.title for j in jobs], ["Junior Dev"])
        self.assertEqual(jobs[0].source, "gemini-search")
        self.assertEqual(errors, {})

    def test_discover_reports_failed_query(self):
        client = NS(models=NS(generate_content=MagicMock(side_effect=RuntimeError("quota"))))
        jobs, errors = web_search.discover_with_gemini(client, ["m"], n_queries=2)
        self.assertEqual(jobs, [])
        self.assertEqual(len(errors), 2)


class TestFinalize(unittest.TestCase):
    def test_drops_dead_and_suspicious_fills_limit(self):
        jobs = [J(url=f"https://a.io/{i}", company=f"C{i}") for i in range(4)]
        cands = [(j, score_job(j, PROFILE)) for j in jobs]
        verdicts = {jobs[0].url: "dead", jobs[1].url: "ok", jobs[2].url: "ok", jobs[3].url: "ok"}
        verify = lambda j: (verdicts[j.url], "note", "")
        def research_fn(j, p, t):
            return {"legitimacy": "suspicious" if j.url.endswith("/1") else "ok", "flags": ["fee"], "summary": "s"}
        out = finalize_leads(cands, 2, PROFILE, verify=verify, research=research_fn)
        self.assertEqual([j.url for j, _, _ in out], ["https://a.io/2", "https://a.io/3"])

    def test_research_failure_keeps_lead(self):
        j = J()
        out = finalize_leads([(j, score_job(j, PROFILE))], 5, PROFILE,
                             verify=lambda x: ("ok", "link checked", ""), research=lambda *a: None)
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0][2]["research"])


class TestRescore(unittest.TestCase):
    def test_short_search_result_is_rescored_with_page_text(self):
        j = Job(source="gemini-search", title="Frontend Intern", company="Lagos Labs", url="https://l.ng/1",
                location="Lagos, Nigeria", remote=False, description="Frontend internship.")
        low = score_job(j, PROFILE)
        self.assertLess(low.score, 60)
        page = "Lagos Labs Frontend Intern. You will use React, TypeScript, Next.js and Tailwind CSS."
        out = finalize_leads([(j, low)], 5, PROFILE, verify=lambda x: ("ok", "link checked", page))
        self.assertEqual(len(out), 1)
        self.assertGreaterEqual(out[0][1].score, 60)

    def test_page_that_does_not_help_is_dropped(self):
        j = Job(source="gemini-search", title="Frontend Intern", company="Lagos Labs", url="https://l.ng/2",
                location="Lagos, Nigeria", remote=False, description="Frontend internship.")
        out = finalize_leads([(j, score_job(j, PROFILE))], 5, PROFILE, verify=lambda x: ("ok", "link checked", "Lagos Labs Frontend Intern. Apply now."))
        self.assertEqual(out, [])


class TestStoreRow(unittest.TestCase):
    def test_enriched_row(self):
        j = J()
        r = {"summary": "They build X.", "why_apply": "Good team.", "requirements": ["React"], "match_notes": "ACES fits.",
             "tech": ["React"], "legitimacy": "ok", "flags": [], "contact_name": "", "contact_email": "careers@acme.io", "contact_url": ""}
        row = store.lead_row(j, score_job(j, PROFILE), {"research": r, "link_note": "link checked"})
        d = dict(zip(store.LEAD_HEADERS, row))
        self.assertIn("Why apply: Good team.", d["Company_Summary"])
        self.assertEqual(d["Contact_Email"], "careers@acme.io")
        self.assertIn("Legitimacy: ok", d["Notes"])
        self.assertIn("Link: link checked", d["Notes"])
        self.assertEqual(len(row), len(store.LEAD_HEADERS))


if __name__ == "__main__":
    unittest.main()


class TestQuotaStops(unittest.TestCase):
    def test_429_stops_everything_without_more_requests(self):
        import gemini_manager as gm
        self.addCleanup(gm.reset)
        gm.reset()
        calls = []
        def gen(model, contents, config):
            calls.append(model)
            raise RuntimeError("429 RESOURCE_EXHAUSTED PerDay quota")
        client = NS(models=NS(generate_content=gen))
        self.assertIsNone(ask_json(client, ["m1", "m2", "m3"], "p"))
        self.assertIsNone(ask_json(client, ["m1", "m2"], "p"))
        self.assertEqual(calls, ["m1"])  # one request in total, no model cycling, nothing after exhaustion
        self.assertTrue(gm.exhausted("text"))
