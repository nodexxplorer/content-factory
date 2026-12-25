import os; os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from job_hunter import config as C
from job_hunter import sources, store
from job_hunter.matching import hard_filter, score_job
from job_hunter.models import Job, make_job_id
from job_hunter.profile import load_profile
from job_hunter.runner import select_leads

PROFILE = load_profile()
NOW = datetime.now(timezone.utc)


def job(title, desc="", loc="Worldwide", remote=True, days=1, url=None, company="Acme"):
    return Job(source="t", title=title, company=company, url=url or f"https://x.io/{title.replace(' ', '-')}",
               location=loc, remote=remote, description=desc, posted_at=NOW - timedelta(days=days))


class TestProfile(unittest.TestCase):
    def test_profile_has_facts_and_no_phone(self):
        self.assertEqual(PROFILE["candidate"]["name"], "Fortune Divinewill")
        self.assertGreaterEqual(len(PROFILE["projects"]), 5)
        raw = open("job_hunter/profile.toml", encoding="utf-8").read()
        self.assertNotIn("+234", raw)
        self.assertNotIn("@gmail", raw)


class TestIds(unittest.TestCase):
    def test_tracking_params_do_not_change_id(self):
        a = make_job_id("https://Remotive.com/jobs/1/?utm_source=x#top")
        b = make_job_id("https://remotive.com/jobs/1")
        self.assertEqual(a, b)


class TestFilters(unittest.TestCase):
    def test_senior_rejected_junior_kept(self):
        self.assertIn("senior", hard_filter(job("Senior Frontend Engineer")))
        self.assertEqual(hard_filter(job("Junior Frontend Developer")), "")

    def test_senior_title_with_junior_word_is_kept(self):
        self.assertEqual(hard_filter(job("Lead Frontend Mentor (Junior track)")), "")

    def test_many_years_rejected(self):
        j = job("React Developer", "You have 5+ years of professional experience with React.")
        self.assertIn("years", hard_filter(j))

    def test_non_target_role_rejected(self):
        self.assertIn("role family", hard_filter(job("Sales Executive")))

    def test_us_only_rejected_but_worldwide_ok(self):
        self.assertIn("location", hard_filter(job("React Developer", "US only. Must be authorized to work in the US.", loc="USA")))
        self.assertEqual(hard_filter(job("React Developer", "Work from anywhere", loc="Worldwide")), "")

    def test_onsite_abroad_rejected_onsite_nigeria_ok(self):
        self.assertIn("on-site", hard_filter(job("Frontend Developer", loc="Berlin", remote=False)))
        self.assertEqual(hard_filter(job("Frontend Developer", loc="Lagos, Nigeria", remote=False)), "")

    def test_related_titles_match(self):
        for t in ("React Engineer", "Machine Learning Intern", "Web3 Developer", "Developer Advocate", "Python Developer"):
            self.assertEqual(hard_filter(job(t)), "", t)


class TestScore(unittest.TestCase):
    def test_junior_react_beats_unclear_level(self):
        d = "We use React, TypeScript, Next.js and Tailwind CSS."
        a = score_job(job("Junior Frontend Developer", d), PROFILE)
        b = score_job(job("Frontend Developer", d, days=20, loc="Remote"), PROFILE)
        self.assertGreater(a.score, b.score)
        self.assertEqual(a.band, "Strong")

    def test_rejected_has_zero_score_and_reason(self):
        a = score_job(job("Senior Staff Engineer"), PROFILE)
        self.assertTrue(a.rejected)
        self.assertEqual(a.score, 0)

    def test_score_is_bounded(self):
        a = score_job(job("Junior React Developer", "React TypeScript JavaScript Python Next.js HTML CSS FastAPI"), PROFILE)
        self.assertLessEqual(a.score, 100)


class TestSelect(unittest.TestCase):
    def test_dedupes_known_and_same_company_title_and_limits(self):
        d = "React and TypeScript"
        j1 = job("Junior React Developer", d, url="https://x.io/1")
        j2 = job("Junior React Developer", d, url="https://x.io/2")        # same company+title
        j3 = job("Junior Web Developer", d, url="https://x.io/3", company="Beta")
        j4 = job("Frontend Intern", d, url="https://x.io/4", company="Gamma")
        known = {j4.job_id}
        picked, passed = select_leads([j1, j2, j3, j4], PROFILE, known, limit=10, min_score=C.MIN_SCORE)
        ids = [j.job_id for j, _ in picked]
        self.assertIn(j1.job_id, ids)
        self.assertNotIn(j2.job_id, ids)
        self.assertNotIn(j4.job_id, ids)
        self.assertEqual(len(select_leads([j1, j3], PROFILE, set(), 1, 0)[0]), 1)


class TestParsers(unittest.TestCase):
    def test_remotive(self):
        data = {"jobs": [{"title": "Junior React Dev", "company_name": "A", "url": "https://remotive.com/j/1",
                          "candidate_required_location": "Worldwide", "job_type": "full_time",
                          "publication_date": "2026-12-15T10:00:00", "description": "<p>Use <b>React</b></p>", "tags": ["react"]}]}
        j = sources.parse_remotive(data)[0]
        self.assertEqual((j.company, j.employment_type, j.description, j.remote), ("A", "full time", "Use React", True))

    def test_remoteok_skips_legal_notice(self):
        data = [{"legal": "notice"}, {"position": "Frontend Dev", "company": "B", "url": "https://remoteok.com/r/1",
                                      "location": "", "date": "2026-12-15T10:00:00+00:00", "tags": ["js"], "description": "x"}]
        out = sources.parse_remoteok(data)
        self.assertEqual([j.title for j in out], ["Frontend Dev"])

    def test_arbeitnow_keeps_remote_only(self):
        data = {"data": [{"title": "A", "company_name": "C", "url": "https://a.io/1", "remote": True, "created_at": 1765800000, "job_types": ["full_time"]},
                         {"title": "B", "company_name": "D", "url": "https://a.io/2", "remote": False}]}
        out = sources.parse_arbeitnow(data)
        self.assertEqual([j.title for j in out], ["A"])
        self.assertIsNotNone(out[0].posted_at)

    def test_wwr_rss(self):
        xml = """<rss><channel><item><title>Acme: Junior Frontend Developer</title>
        <link>https://weworkremotely.com/remote-jobs/acme-junior</link><region>Anywhere in the World</region>
        <pubDate>Tue, 15 Dec 2026 09:00:00 +0000</pubDate><description>&lt;p&gt;React role&lt;/p&gt;</description></item></channel></rss>"""
        j = sources.parse_wwr_rss(xml)[0]
        self.assertEqual((j.company, j.title, j.location), ("Acme", "Junior Frontend Developer", "Anywhere in the World"))
        self.assertEqual(j.description, "React role")

    def test_one_failing_source_does_not_stop_others(self):
        ok = [job("Junior Web Developer")]
        with patch.dict(sources.SOURCES, {"a": MagicMock(side_effect=RuntimeError("boom")), "b": MagicMock(return_value=ok)}, clear=True):
            jobs, errors = sources.fetch_all()
        self.assertEqual(len(jobs), 1)
        self.assertIn("a", errors)


class TestStore(unittest.TestCase):
    def test_tabs_created_and_only_new_rows_appended(self):
        leads_ws, runs_ws = MagicMock(), MagicMock()
        leads_ws.col_values.return_value = ["Job_ID", "abc123"]
        with patch.object(store, "_tabs", return_value=(leads_ws, runs_ws)):
            self.assertEqual(store.existing_job_ids(), {"abc123"})
            j = job("Junior React Developer", "React")
            n = store.append_leads([(j, score_job(j, PROFILE))])
            store.log_run("discover", 10, 4, n, {"x": "err"})
        self.assertEqual(n, 1)
        row = leads_ws.append_rows.call_args[0][0][0]
        self.assertEqual(len(row), len(store.LEAD_HEADERS))
        self.assertEqual(row[store.LEAD_HEADERS.index("Status")], "New")
        self.assertEqual(len(runs_ws.append_row.call_args[0][0]), len(store.RUN_HEADERS))


if __name__ == "__main__":
    unittest.main()
