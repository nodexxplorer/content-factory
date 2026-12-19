"""Finds listings the job boards miss (Nigeria, international, company career pages)
by asking Gemini to search the web. Output is only a set of CANDIDATES: every link is
checked by verify.py before it can reach the sheet, because models can invent URLs."""
import os
from datetime import datetime, timezone

from .gemini_util import ask_json
from .models import Job

QUERIES = [
    "junior frontend developer OR web developer jobs in Nigeria (Lagos, Abuja, Uyo, remote Nigeria)",
    "internship OR entry-level software developer roles open to Nigerians or Africa-based candidates",
    "junior React OR Next.js OR TypeScript developer remote worldwide, open to applicants from Africa",
    "junior machine learning OR AI engineer OR data science intern remote, open to Africa",
    "junior Web3 OR blockchain developer OR smart contract intern remote worldwide",
    "developer advocate OR developer relations OR technical writer OR community manager junior remote Africa",
    "freelance OR part-time web developer contracts for startups, remote worldwide",
    "startup career pages hiring junior frontend OR full-stack developers (Greenhouse, Lever, Ashby, Workable)",
]

PROMPT = """Today is {today}. Search the web for job openings that are open RIGHT NOW and match this search:

{query}

The candidate is a junior developer in Nigeria (React, TypeScript, Next.js, Python, FastAPI).
Rules:
- Only real, currently open listings with a direct link to the posting or the company's careers page.
- Skip anything that asks the applicant to pay money, and skip jobs restricted to the US, UK or EU.
- Never invent a company, role or URL. If you find fewer than {n}, return fewer.
- Return ONLY a JSON array, at most {n} items, each exactly like:
  {{"title": "...", "company": "...", "url": "https://...", "location": "...", "remote": true,
    "employment_type": "full-time|part-time|internship|freelance|contract", "posted": "YYYY-MM-DD or empty",
    "summary": "one sentence about the role"}}
"""


def pick_queries(n: int, now: datetime | None = None) -> list[str]:
    """Rotate through the query list so every run covers a different slice."""
    now = now or datetime.now(timezone.utc)
    slot = now.timetuple().tm_yday * 2 + (1 if now.hour >= 12 else 0)
    start = (slot * n) % len(QUERIES)
    return [QUERIES[(start + i) % len(QUERIES)] for i in range(min(n, len(QUERIES)))]


def _job_from_item(item: dict) -> Job | None:
    url = str(item.get("url", "")).strip()
    title = str(item.get("title", "")).strip()
    if not url.startswith("http") or not title:
        return None
    posted = None
    try:
        posted = datetime.fromisoformat(str(item.get("posted", "")).strip()).replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    return Job(
        source="gemini-search", title=title, company=str(item.get("company", "")).strip(), url=url,
        location=str(item.get("location", "")).strip(), remote=item.get("remote") if isinstance(item.get("remote"), bool) else None,
        employment_type=str(item.get("employment_type", "")).strip(), description=str(item.get("summary", "")).strip(),
        posted_at=posted,
    )


def discover_with_gemini(client, models: list[str], n_queries: int | None = None, per_query: int = 6) -> tuple[list[Job], dict[str, str]]:
    if n_queries is None:
        raw = os.getenv("JOB_SEARCH_QUERIES", "").strip()
        n_queries = int(raw) if raw.isdigit() else 2
    jobs: list[Job] = []
    errors: dict[str, str] = {}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for q in pick_queries(n_queries):
        items = ask_json(client, models, PROMPT.format(today=today, query=q, n=per_query), expect="array", feature="job_search")
        if items is None:
            errors[q[:40]] = "no usable answer from Gemini"
            continue
        found = [j for j in (_job_from_item(i) for i in items if isinstance(i, dict)) if j]
        print(f"[Jobs] gemini-search: {len(found)} candidates for '{q[:50]}...'")
        jobs += found
    return jobs, errors
