"""Checks that a listing link is real and still open before it reaches your sheet."""
import re

import requests

from . import config as C
from .models import Job, canonical_url

CLOSED_PHRASES = (
    "no longer accepting", "no longer available", "position has been filled", "job is closed",
    "this job has expired", "posting has expired", "applications are closed", "job not found",
    "this position is closed", "page not found", "role has been filled",
)
BLOCKED_STATUS = {401, 403, 429, 999}  # sites that refuse bots, such as LinkedIn: cannot be checked


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9\+\#\.]{3,}", (s or "").lower())]


def fetch_page(url: str) -> tuple[int, str, str]:
    """Return (status, final_url, text). Raises on network errors."""
    resp = requests.get(url, headers={"User-Agent": C.USER_AGENT}, timeout=C.HTTP_TIMEOUT, allow_redirects=True)
    text = re.sub(r"\s+", " ", re.sub(r"<(script|style)[\s\S]*?</\1>|<[^>]+>", " ", resp.text or ""))[:30000]
    return resp.status_code, resp.url, text


def check_listing(job: Job, fetch=fetch_page) -> tuple[str, str, str]:
    """Return (state, note, page_text). state is 'ok', 'unverified' or 'dead'."""
    try:
        status, final_url, text = fetch(job.url)
    except Exception as exc:
        return "unverified", f"could not open link ({type(exc).__name__})", ""
    if status in BLOCKED_STATUS:
        return "unverified", f"site blocks automatic checks (HTTP {status})", ""
    if status >= 400:
        return "dead", f"link returned HTTP {status}", ""
    low = text.lower()
    if any(p in low for p in CLOSED_PHRASES):
        return "dead", "page says the job is closed", text
    title_hits = sum(1 for w in set(_words(job.title)) if w in low)
    company_ok = not job.company or any(w in low for w in _words(job.company)[:3])
    if title_hits == 0 and not company_ok:
        return "dead", "page does not mention the job title or company", text
    job.url = canonical_url(final_url) if canonical_url(final_url) else job.url
    return "ok", "link checked", text
