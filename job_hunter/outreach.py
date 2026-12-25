"""Phase 4: send what you approved, and remind you about follow-ups.

You stay in control through the Status column of the Job_Leads tab:
  Approved            -> the drafted email is sent to the verified Contact_Email
  Follow_Up_Approved  -> the follow-up message is sent as a reply in the same thread
Nothing else is ever sent. LinkedIn messages are never sent by this code.

    python -m job_hunter.outreach --dry-run     # show what would happen, change nothing
    python -m job_hunter.outreach               # send approved emails, remind about follow-ups
"""
import argparse
import html
import os
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from . import config as C

BLOCKED_LOCALS = {"noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
PLACEHOLDER_RE = re.compile(r"\[[^\]\n]{1,40}\]|\bTODO\b|\{\{|\}\}")


def check_recipient(addr: str, sender: str) -> str:
    """Return '' if the address is fine to email, otherwise why not."""
    addr = (addr or "").strip()
    if not EMAIL_RE.match(addr):
        return "no valid contact email"
    if addr.split("@")[0].lower() in BLOCKED_LOCALS:
        return "address is a no-reply mailbox"
    if sender and addr.lower() == sender.lower():
        return "address is your own"
    return ""


def check_content(subject: str, body: str) -> str:
    if not subject.strip() or not body.strip():
        return "subject or body is empty"
    if PLACEHOLDER_RE.search(subject + "\n" + body):
        return "the text still has a placeholder like [Name] or TODO"
    if len(body) > 3000:
        return "body is longer than 3000 characters"
    return ""


def build_message(sender: str, sender_name: str, to: str, subject: str, body: str, reply_to_id: str = "") -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender))
    msg["To"] = to
    msg["Reply-To"] = sender
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    if reply_to_id:
        msg["In-Reply-To"] = reply_to_id
        msg["References"] = reply_to_id
    msg.set_content(body)
    return msg


def smtp_send(msg: EmailMessage) -> None:
    """Send through Gmail with an app password. Raises on any failure."""
    user = os.getenv("OUTREACH_EMAIL", "").strip()
    pwd = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not user or not pwd:
        raise RuntimeError("OUTREACH_EMAIL or GMAIL_APP_PASSWORD is not set")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(user, pwd)
        server.send_message(msg)


def _status(rec: dict) -> str:
    return (rec.get("Status") or "").strip().lower().replace(" ", "_").replace("-", "_")


def _note(rec: dict, text: str) -> str:
    old = (rec.get("Notes") or "").strip()
    return f"{old} | {text}" if old else text


def run_outreach(repo, sender: str, sender_name: str, send=smtp_send, now: datetime | None = None,
                 dry_run: bool = False, do_send: bool = True, do_remind: bool = True,
                 max_per_day: int = C.MAX_EMAILS_PER_DAY) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    stamp = now.strftime("%Y-%m-%d %H:%M")
    summary = {"sent": [], "followed_up": [], "needs_you": [], "failed": [], "reminders": [], "skipped_cap": []}

    leads = repo.read_leads()
    log = repo.sent_rows()
    sent_today = sum(1 for r in log if r.get("Sent_At", "").startswith(today) and r.get("Result") == "sent")
    cutoff = (now - timedelta(days=C.SAME_RECIPIENT_COOLDOWN_DAYS)).strftime("%Y-%m-%d")

    def write(row, fields):
        if not dry_run:
            repo.update_lead(row, fields)

    def original_message_id(job_id: str) -> str:
        for r in log:
            if r.get("Job_ID") == job_id and r.get("Kind") == "email" and r.get("Result") == "sent":
                return r.get("Message_ID", "")
        return ""

    if do_send:
        for rec in leads:
            st = _status(rec)
            if st not in ("approved", "follow_up_approved"):
                continue
            followup = st == "follow_up_approved"
            kind = "follow_up" if followup else "email"
            label = f"{rec.get('Title', '')} at {rec.get('Company', '')}"
            to = (rec.get("Contact_Email") or "").strip()
            subject = rec.get("Email_Subject", "")
            body = rec.get("Follow_Up_Message", "") if followup else rec.get("Email_Body", "")
            if followup:
                subject = "Re: " + re.sub(r"^re:\s*", "", subject, flags=re.I)

            # Never send the same thing twice.
            if any(r.get("Job_ID") == rec["Job_ID"] and r.get("Kind") == kind and r.get("Result") == "sent" for r in log):
                write(rec["_row"], {"Status": "Followed_Up" if followup else "Sent"})
                continue
            if followup and not original_message_id(rec["Job_ID"]):
                problem = "no earlier email from this tool to reply to"
            else:
                problem = check_recipient(to, sender) or check_content(subject, body)
            if not problem and not followup:
                recent = [r for r in log if r.get("To", "").lower() == to.lower() and r.get("Result") == "sent"
                          and r.get("Sent_At", "")[:10] >= cutoff]
                if recent:
                    problem = f"you already emailed {to} on {recent[-1]['Sent_At'][:10]}"
            if problem:
                summary["needs_you"].append(f"{label}: {problem}")
                write(rec["_row"], {"Status": "Manual", "Notes": _note(rec, f"Not sent: {problem}. Send it yourself, then set Status.")})
                continue
            if sent_today >= max_per_day:
                summary["skipped_cap"].append(label)
                continue

            msg = build_message(sender, sender_name, to, subject, body, original_message_id(rec["Job_ID"]) if followup else "")
            if dry_run:
                print(f"[Outreach] DRY RUN {kind} to {to}: {subject}")
                summary["followed_up" if followup else "sent"].append(label)
                sent_today += 1
                continue
            try:
                send(msg)
            except Exception as exc:
                reason = (str(exc).splitlines()[0] if str(exc) else type(exc).__name__)[:120]
                summary["failed"].append(f"{label}: {reason}")
                repo.update_lead(rec["_row"], {"Status": "Send_Failed", "Notes": _note(rec, f"Send failed: {reason}. Set Status back to Approved to retry.")})
                continue
            entry = {"Sent_At": stamp, "Job_ID": rec["Job_ID"], "Kind": kind, "To": to, "Subject": subject,
                     "Message_ID": msg["Message-ID"], "Result": "sent"}
            log.append(entry)
            repo.append_sent(entry)
            sent_today += 1
            fields = {"Status": "Followed_Up" if followup else "Sent"}
            if not followup:
                fields["Sent_At"] = stamp
                fields["Follow_Up_On"] = (now + timedelta(days=7)).strftime("%Y-%m-%d")
            repo.update_lead(rec["_row"], fields)
            summary["followed_up" if followup else "sent"].append(label)
            print(f"[Outreach] sent {kind} to {to} for {label}")

    if do_remind:
        for rec in leads:
            if _status(rec) != "sent":
                continue
            due = (rec.get("Follow_Up_On") or "").strip()
            if not due or due > today or rec.get("Last_Reminder", "") == today:
                continue
            summary["reminders"].append(rec)
            write(rec["_row"], {"Last_Reminder": today})
    return summary


def format_report(summary: dict) -> str:
    esc = html.escape
    lines = []
    if summary["sent"]:
        lines.append("<b>Emails sent</b>\n" + "\n".join("• " + esc(s) for s in summary["sent"]))
    if summary["followed_up"]:
        lines.append("<b>Follow-ups sent</b>\n" + "\n".join("• " + esc(s) for s in summary["followed_up"]))
    if summary["needs_you"]:
        lines.append("<b>Needs you (not sent)</b>\n" + "\n".join("• " + esc(s) for s in summary["needs_you"]))
    if summary["failed"]:
        lines.append("<b>Failed to send</b>\n" + "\n".join("• " + esc(s) for s in summary["failed"]))
    if summary["skipped_cap"]:
        lines.append(f"<b>Waiting for tomorrow</b> (daily limit reached): {esc(', '.join(summary['skipped_cap']))}")
    if summary["reminders"]:
        items = []
        for r in summary["reminders"][:6]:
            items.append(f"• {esc(r.get('Title', ''))} at {esc(r.get('Company', ''))}, emailed {esc(r.get('Sent_At', '')[:10])}\n"
                         f"<pre>{esc(r.get('Follow_Up_Message', '') or 'No follow-up draft.')}</pre>")
        lines.append(f"<b>{len(summary['reminders'])} follow-up(s) due</b>\nSet Status to Follow_Up_Approved to send it by email, "
                     "or send it yourself and mark Replied or Applied.\n" + "\n".join(items))
    return "\n\n".join(lines)


def main() -> int:
    from dotenv import load_dotenv

    load_dotenv()
    ap = argparse.ArgumentParser(description="Job Hunter outreach: send approved emails, remind about follow-ups")
    ap.add_argument("--dry-run", action="store_true", help="Show what would be sent. Sends and writes nothing.")
    ap.add_argument("--no-send", action="store_true", help="Only remind")
    ap.add_argument("--no-remind", action="store_true", help="Only send")
    args = ap.parse_args()

    from .profile import load_profile
    from . import notify, store

    sender = os.getenv("OUTREACH_EMAIL", "").strip()
    if not sender and not args.dry_run and not args.no_send:
        print("[Outreach] OUTREACH_EMAIL is not set. Add it before sending.")
        return 1
    name = load_profile()["candidate"]["name"]
    do_remind = not args.no_remind
    if do_remind and os.getenv("GITHUB_EVENT_NAME", "") == "schedule":
        from .switch import is_enabled

        if not is_enabled():
            do_remind = False  # switched off: still send what you approved, but no daily reminders
    summary = run_outreach(store.SheetRepo(), sender, name, dry_run=args.dry_run,
                           do_send=not args.no_send, do_remind=do_remind)
    report = format_report(summary)
    print(report.replace("<b>", "").replace("</b>", "").replace("<pre>", "").replace("</pre>", "") or "[Outreach] Nothing to do.")
    if report and not args.dry_run:
        notify.send_html(report)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
