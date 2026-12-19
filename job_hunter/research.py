"""Company research for each lead, using Google Search grounding.
Contact details are kept ONLY if they appear in the posting or the fetched page."""
import json
import re

from . import legitimacy
from .gemini_util import ask_json
from .models import Job

PROMPT = """Research this company and job for a junior developer deciding whether to apply.
Use web search. Use only what you actually find. If you cannot find something, leave it empty.
Never guess an email address or a person's name.

Company: {company}
Role: {title}
Posting link: {url}
Posting text (may be partial): {text}

Candidate facts (the only things you may say about the candidate): {profile}

Return ONLY one JSON object:
{{"company_summary": "2 sentences: what they build and who for",
  "tech": ["technologies they use, if known"],
  "why_apply": "one honest sentence on why this company is worth applying to",
  "requirements": ["top 4 requirements from the posting"],
  "match_notes": "one sentence on which of the candidate's real projects or skills fit, using only the facts above",
  "legitimacy": "ok | unclear | suspicious",
  "red_flags": ["anything odd, such as fees, no company website, vague posting"],
  "contact_name": "recruiter or hiring manager named in the posting or on the company site, else empty",
  "contact_email": "public careers or recruiter email shown in the posting or on the company site, else empty",
  "contact_url": "public LinkedIn or careers URL of that contact, else empty"}}
"""


def _compact_profile(profile: dict) -> str:
    c = profile["candidate"]
    projects = [f'{p["name"]} ({p["stack"]}): {p["proof"]}' for p in profile.get("projects", [])]
    return json.dumps({"name": c["name"], "summary": c["summary"], "projects": projects,
                       "skills": profile["skills"]["core"]}, ensure_ascii=False)


def _in_text(needle: str, *haystacks: str) -> bool:
    n = needle.strip().lower()
    return bool(n) and any(n in (h or "").lower() for h in haystacks)


def clean_research(raw: dict, job: Job, page_text: str) -> dict:
    """Keep contacts only when the text proves them, and merge in code-side scam checks."""
    posting = f"{job.description} {page_text}"
    email = str(raw.get("contact_email", "")).strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not _in_text(email, posting):
        email = ""
    name = str(raw.get("contact_name", "")).strip()
    if not _in_text(name, posting):
        name = ""
    url = str(raw.get("contact_url", "")).strip()
    if not url.startswith("http") or not _in_text(url.split("?")[0].rstrip("/"), posting):
        url = ""

    rejects, notes = legitimacy.check(posting)
    verdict = str(raw.get("legitimacy", "unclear")).strip().lower()
    if verdict not in ("ok", "unclear", "suspicious"):
        verdict = "unclear"
    flags = [str(f) for f in (raw.get("red_flags") or []) if f][:4] + notes
    if rejects:
        verdict = "suspicious"
        flags += rejects
    return {
        "summary": str(raw.get("company_summary", "")).strip(),
        "why_apply": str(raw.get("why_apply", "")).strip(),
        "requirements": [str(r) for r in (raw.get("requirements") or [])][:4],
        "match_notes": str(raw.get("match_notes", "")).strip(),
        "tech": [str(t) for t in (raw.get("tech") or [])][:8],
        "legitimacy": verdict, "flags": flags,
        "contact_name": name, "contact_email": email, "contact_url": url,
    }


def research_lead(client, models: list[str], job: Job, profile: dict, page_text: str = "") -> dict | None:
    text = (page_text or job.description)[:3500]
    raw = ask_json(client, models, PROMPT.format(
        company=job.company, title=job.title, url=job.url, text=text, profile=_compact_profile(profile)),
        expect="object", feature="job_research")
    if raw is None:
        return None
    return clean_research(raw, job, page_text or "")
