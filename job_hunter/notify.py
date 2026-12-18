"""Telegram digest for Job Hunter. Uses the same bot as the content factory."""
import html
import os

import requests

LIMIT = 3800  # Telegram caps a message at 4096 characters


def _send(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[Telegram] Skipped job digest (TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set).")
        return False
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=15,
    )
    if not resp.ok:
        print(f"[Telegram] Job digest failed: HTTP {resp.status_code}")
    return resp.ok


def build_messages(leads: list[tuple], errors: dict[str, str] | None = None) -> list[str]:
    """Return the digest split into messages under Telegram's limit."""
    esc = html.escape
    strong = sum(1 for _, a, _ in leads if a.band == "Strong")
    head = f"<b>Job Hunter: {len(leads)} new lead{'s' if len(leads) != 1 else ''}</b>"
    if strong:
        head += f" ({strong} strong)"
    blocks = []
    for job, a, extra in leads:
        r = extra.get("research") or {}
        d = extra.get("drafts") or {}
        b = f"<b>{a.score}</b> {esc(job.title)} at {esc(job.company)}\n"
        if r.get("summary"):
            b += esc(r["summary"][:200]) + "\n"
        b += f"{esc(job.url)}\n"
        if r.get("contact_email") or r.get("contact_url"):
            b += "Contact: " + esc(r.get("contact_email") or r.get("contact_url")) + "\n"
        if d and a.band == "Strong":
            b += f"\nLinkedIn message:\n<pre>{esc(d['linkedin_dm'])}</pre>"
        elif d:
            b += "Drafts are in the sheet.\n"
        blocks.append(b)
    tail = "\nNothing has been sent. Review the Job_Leads tab, then send what you like."
    if errors:
        tail += "\nSources with problems: " + esc(", ".join(errors))
    messages, cur = [], head + "\n\n"
    for b in blocks:
        if len(cur) + len(b) + 2 > LIMIT:
            messages.append(cur.rstrip())
            cur = ""
        cur += b + "\n"
    messages.append((cur + tail).rstrip())
    return messages


def send_digest(leads: list[tuple], errors: dict[str, str] | None = None) -> bool:
    if not leads:
        return False
    return all([_send(m) for m in build_messages(leads, errors)])


def send_alert(text: str) -> bool:
    return _send(f"<b>Job Hunter</b>\n{html.escape(text)[:LIMIT]}")


def send_html(text: str) -> bool:
    """Send an already-escaped HTML message (split if it is too long)."""
    parts = [text[i:i + LIMIT] for i in range(0, len(text), LIMIT)] or [text]
    return all([_send(p) for p in parts])
