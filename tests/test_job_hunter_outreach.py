import os; os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from job_hunter import outreach, store

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
SENDER = "me@example.com"


def lead(row=2, job_id="a1", status="Approved", **kw):
    rec = {h: "" for h in store.LEAD_HEADERS}
    rec.update({"Job_ID": job_id, "Title": "Junior React Developer", "Company": "Acme", "Status": status,
                "Contact_Email": "careers@acme.io", "Email_Subject": "Junior React Developer: ACES Zone builder",
                "Email_Body": "Hi,\n\nAcme builds dashboards. Role: https://acme.io/jobs/1\n\nFortune Divinewill",
                "Follow_Up_Message": "Hi, following up on the React role.", "_row": row})
    rec.update(kw)
    return rec


class FakeRepo:
    def __init__(self, leads, sent=None):
        self.leads, self.sent = leads, sent or []
        self.updates = []

    def read_leads(self):
        return self.leads

    def update_lead(self, row, fields):
        self.updates.append((row, fields))

    def sent_rows(self):
        return list(self.sent)

    def append_sent(self, rec):
        self.sent.append(rec)

    def last(self, row):
        merged = {}
        for r, f in self.updates:
            if r == row:
                merged.update(f)
        return merged


def run(repo, **kw):
    sender = MagicMock()
    out = outreach.run_outreach(repo, SENDER, "Fortune Divinewill", send=sender, now=NOW, **kw)
    return out, sender


class TestValidation(unittest.TestCase):
    def test_recipient_rules(self):
        self.assertEqual(outreach.check_recipient("careers@acme.io", SENDER), "")
        self.assertTrue(outreach.check_recipient("", SENDER))
        self.assertTrue(outreach.check_recipient("not-an-email", SENDER))
        self.assertTrue(outreach.check_recipient("no-reply@acme.io", SENDER))
        self.assertTrue(outreach.check_recipient(SENDER.upper(), SENDER))

    def test_content_rules(self):
        self.assertEqual(outreach.check_content("Hi", "Body"), "")
        self.assertTrue(outreach.check_content("", "Body"))
        self.assertTrue(outreach.check_content("Hi", "Dear [Name], hello"))
        self.assertTrue(outreach.check_content("Hi", "TODO write this"))
        self.assertTrue(outreach.check_content("Hi", "x" * 3001))

    def test_message_headers(self):
        m = outreach.build_message(SENDER, "Fortune Divinewill", "careers@acme.io", "Subj", "Body", "<orig@x>")
        self.assertEqual((m["To"], m["Reply-To"], m["In-Reply-To"]), ("careers@acme.io", SENDER, "<orig@x>"))
        self.assertIn("Fortune Divinewill", m["From"])


class TestSending(unittest.TestCase):
    def test_sends_only_approved_rows(self):
        repo = FakeRepo([lead(2, "a1", "Approved"), lead(3, "b2", "Drafted"), lead(4, "c3", "Skipped"), lead(5, "d4", "New")])
        out, sender = run(repo)
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(out["sent"], ["Junior React Developer at Acme"])
        f = repo.last(2)
        self.assertEqual(f["Status"], "Sent")
        self.assertEqual(f["Follow_Up_On"], "2026-12-27")
        self.assertEqual(repo.sent[0]["Kind"], "email")
        self.assertEqual(repo.last(3), {})

    def test_never_sends_twice(self):
        repo = FakeRepo([lead(2, "a1", "Approved")], sent=[{"Sent_At": "2026-12-19 09:00", "Job_ID": "a1", "Kind": "email",
                                                          "To": "careers@acme.io", "Result": "sent", "Message_ID": "<m>"}])
        out, sender = run(repo)
        sender.assert_not_called()
        self.assertEqual(repo.last(2)["Status"], "Sent")

    def test_missing_email_goes_to_manual_not_sent(self):
        repo = FakeRepo([lead(2, "a1", "Approved", Contact_Email="")])
        out, sender = run(repo)
        sender.assert_not_called()
        self.assertEqual(repo.last(2)["Status"], "Manual")
        self.assertIn("no valid contact email", out["needs_you"][0])

    def test_placeholder_in_edited_draft_blocks_send(self):
        repo = FakeRepo([lead(2, "a1", "Approved", Email_Body="Hi [Name], hello")])
        out, sender = run(repo)
        sender.assert_not_called()
        self.assertEqual(repo.last(2)["Status"], "Manual")

    def test_same_recipient_cooldown(self):
        prev = {"Sent_At": "2026-12-10 09:00", "Job_ID": "zz", "Kind": "email", "To": "Careers@Acme.io", "Result": "sent", "Message_ID": "<m>"}
        repo = FakeRepo([lead(2, "a1", "Approved")], sent=[prev])
        out, sender = run(repo)
        sender.assert_not_called()
        self.assertIn("already emailed", out["needs_you"][0])

    def test_old_contact_outside_cooldown_is_fine(self):
        prev = {"Sent_At": "2026-10-01 09:00", "Job_ID": "zz", "Kind": "email", "To": "careers@acme.io", "Result": "sent", "Message_ID": "<m>"}
        out, sender = run(FakeRepo([lead(2, "a1", "Approved")], sent=[prev]))
        self.assertEqual(sender.call_count, 1)

    def test_daily_cap(self):
        leads = [lead(i + 2, f"j{i}", "Approved", Contact_Email=f"hr{i}@co{i}.io") for i in range(4)]
        repo = FakeRepo(leads)
        out, sender = run(repo, max_per_day=2)
        self.assertEqual(sender.call_count, 2)
        self.assertEqual(len(out["skipped_cap"]), 2)
        self.assertEqual(repo.last(4), {})  # untouched, still Approved for tomorrow

    def test_cap_counts_todays_earlier_sends(self):
        earlier = [{"Sent_At": "2026-12-20 07:00", "Job_ID": f"e{i}", "Kind": "email", "To": f"x{i}@y.io", "Result": "sent", "Message_ID": "<m>"} for i in range(2)]
        out, sender = run(FakeRepo([lead(2, "a1", "Approved")], sent=earlier), max_per_day=2)
        sender.assert_not_called()

    def test_send_failure_is_recorded_and_not_retried(self):
        repo = FakeRepo([lead(2, "a1", "Approved")])
        sender = MagicMock(side_effect=RuntimeError("535 bad credentials"))
        out = outreach.run_outreach(repo, SENDER, "F", send=sender, now=NOW)
        self.assertEqual(repo.last(2)["Status"], "Send_Failed")
        self.assertEqual(repo.sent, [])
        self.assertIn("535", out["failed"][0])
        self.assertEqual(sender.call_count, 1)

    def test_dry_run_sends_and_writes_nothing(self):
        repo = FakeRepo([lead(2, "a1", "Approved"), lead(3, "b2", "Approved", Contact_Email="")])
        out, sender = run(repo, dry_run=True)
        sender.assert_not_called()
        self.assertEqual(repo.updates, [])
        self.assertEqual(repo.sent, [])
        self.assertEqual(len(out["sent"]), 1)
        self.assertEqual(len(out["needs_you"]), 1)


class TestFollowUps(unittest.TestCase):
    ORIG = {"Sent_At": "2026-12-12 09:00", "Job_ID": "a1", "Kind": "email", "To": "careers@acme.io", "Result": "sent", "Message_ID": "<orig@x>"}

    def test_approved_followup_is_threaded_reply(self):
        repo = FakeRepo([lead(2, "a1", "Follow_Up_Approved")], sent=[dict(self.ORIG)])
        out, sender = run(repo)
        msg = sender.call_args[0][0]
        self.assertEqual(msg["In-Reply-To"], "<orig@x>")
        self.assertTrue(msg["Subject"].startswith("Re: "))
        self.assertEqual(repo.last(2)["Status"], "Followed_Up")
        self.assertEqual(repo.sent[-1]["Kind"], "follow_up")

    def test_followup_without_original_goes_manual(self):
        out, sender = run(FakeRepo([lead(2, "a1", "Follow_Up_Approved")]))
        sender.assert_not_called()
        self.assertIn("no earlier email", out["needs_you"][0])

    def test_followup_sent_only_once(self):
        fu = {**self.ORIG, "Kind": "follow_up", "Message_ID": "<f>"}
        out, sender = run(FakeRepo([lead(2, "a1", "Follow_Up_Approved")], sent=[dict(self.ORIG), fu]))
        sender.assert_not_called()

    def test_due_reminder_once_per_day(self):
        sent_lead = lead(2, "a1", "Sent", Follow_Up_On="2026-12-19", Sent_At="2026-12-12 09:00")
        repo = FakeRepo([sent_lead, lead(3, "b2", "Sent", Follow_Up_On="2026-12-28"),
                         lead(4, "c3", "Sent", Follow_Up_On="2026-12-18", Last_Reminder="2026-12-20")])
        out, _ = run(repo)
        self.assertEqual([r["Job_ID"] for r in out["reminders"]], ["a1"])
        self.assertEqual(repo.last(2)["Last_Reminder"], "2026-12-20")
        self.assertIn("1 follow-up(s) due", outreach.format_report(out))

    def test_replied_rows_get_no_reminder(self):
        out, _ = run(FakeRepo([lead(2, "a1", "Replied", Follow_Up_On="2026-12-01")]))
        self.assertEqual(out["reminders"], [])


class TestSmtp(unittest.TestCase):
    def test_smtp_send_logs_in_and_sends_over_ssl(self):
        from unittest.mock import patch
        msg = outreach.build_message(SENDER, "F", "careers@acme.io", "Subj", "Body")
        with patch.dict("os.environ", {"OUTREACH_EMAIL": SENDER, "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"}), \
             patch("job_hunter.outreach.smtplib.SMTP_SSL") as ssl:
            outreach.smtp_send(msg)
        server = ssl.return_value.__enter__.return_value
        server.login.assert_called_once_with(SENDER, "abcdefghijklmnop")
        server.send_message.assert_called_once_with(msg)
        self.assertEqual(ssl.call_args[0][:2], ("smtp.gmail.com", 465))

    def test_missing_credentials_raise(self):
        from unittest.mock import patch
        msg = outreach.build_message(SENDER, "F", "careers@acme.io", "Subj", "Body")
        with patch.dict("os.environ", {"OUTREACH_EMAIL": "", "GMAIL_APP_PASSWORD": ""}):
            with self.assertRaises(RuntimeError):
                outreach.smtp_send(msg)


class TestReport(unittest.TestCase):
    def test_report_escapes_html(self):
        s = {"sent": ["Role <b> at A&B"], "followed_up": [], "needs_you": [], "failed": [], "reminders": [], "skipped_cap": []}
        self.assertIn("Role &lt;b&gt; at A&amp;B", outreach.format_report(s))

    def test_empty_summary_empty_report(self):
        s = {k: [] for k in ("sent", "followed_up", "needs_you", "failed", "reminders", "skipped_cap")}
        self.assertEqual(outreach.format_report(s), "")


class TestSheetRepo(unittest.TestCase):
    def test_read_and_update_by_header(self):
        from unittest.mock import patch
        leads_ws, sent_ws = MagicMock(), MagicMock()
        leads_ws.row_values.return_value = list(store.LEAD_HEADERS)
        row = ["a1"] + [""] * (len(store.LEAD_HEADERS) - 1)
        leads_ws.get_all_values.return_value = [list(store.LEAD_HEADERS), row, [""] * len(store.LEAD_HEADERS)]
        with patch.object(store, "_open_spreadsheet"), \
             patch.object(store, "_get_or_create_tab", side_effect=[leads_ws, sent_ws]):
            repo = store.SheetRepo()
            rows = repo.read_leads()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["_row"], 2)
            repo.update_lead(2, {"Status": "Sent", "Nope": "x"})
        cells = leads_ws.update_cells.call_args[0][0]
        self.assertEqual(len(cells), 1)
        self.assertEqual((cells[0].row, cells[0].col), (2, store.LEAD_HEADERS.index("Status") + 1))


if __name__ == "__main__":
    unittest.main()
