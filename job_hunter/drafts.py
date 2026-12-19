"""Personalised outreach drafts. Gemini writes them from verified facts only, then
code checks them: length, links, placeholders, invented experience and stock phrases.
A draft that fails after one retry is not stored, so the sheet never holds junk."""
import json
import os
import re

from .gemini_util import ask_json
from .models import Job

LIMITS = {"linkedin_note": 200, "linkedin_dm": 650, "email_subject": 90, "email_body": 1500, "follow_up": 450}

PROMPT = """Write outreach for a junior developer applying to one job. Write like a real person: plain,
warm, specific. Short sentences. No hype.

JOB
Title: {title}
Company: {company}
Job link: {url}
About the company (researched): {summary}
Why it is a good place to apply: {why_apply}
What the job asks for: {requirements}
Contact person (use their first name only if given): {contact}

CANDIDATE FACTS. You may use ONLY these. Do not add any experience, employer, number or skill that is not here.
{profile}
Candidate links you may include: {links}
Candidate sign-off name: {name}

WRITE THESE FIVE PIECES
1. linkedin_note: connection request note, MAX 200 characters, no links.
2. linkedin_dm: message to send after connecting, MAX 650 characters. Must include the job link.
3. email_subject: MAX 90 characters, specific, no clickbait.
4. email_body: MAX 1500 characters. Must include the job link and at least one candidate link if any are listed. End with the sign-off name.
5. follow_up: a short nudge for one week later, MAX 450 characters.

RULES
- Open with something true about THIS company (from the research above), not a compliment about "your amazing team".
- Name one or two of the candidate's real projects and say in one line what it proves for this job.
- One clear ask: a short chat, or confirming the role is still open.
- Greeting: "Hi <first name>," if a contact is given, otherwise "Hi,". No placeholders, no square brackets.
- Do not claim years of experience. He is a recent graduate and says so plainly if relevant.
- Never use em dashes or en dashes. Never write "I am writing to express", "passionate", "excited to apply",
  "esteemed", "leverage", "synergy", "dear hiring manager", "I hope this email finds you well".
- Only use links from the lists above.

Return ONLY a JSON object with the keys linkedin_note, linkedin_dm, email_subject, email_body, follow_up.
"""

BANNED = [
    "i am writing to express", "passionate", "excited to apply", "esteemed", "leverage", "synergy",
    "dear hiring manager", "i hope this email finds you well", "to whom it may concern",
]
URL_RE = re.compile(r"https?://[^\s)>\]\"']+")


def _clean_dashes(text: str) -> str:
    return re.sub(r"\s*[\u2014\u2013]\s*", ", ", text)


def allowed_links(job: Job, profile: dict) -> list[str]:
    links = [v for v in profile.get("links", {}).values() if v]
    return links


def check_draft(d: dict, job: Job, profile: dict) -> list[str]:
    """Return a list of hard problems. Empty list means the draft is acceptable."""
    problems: list[str] = []
    allowed = {u.rstrip("/").lower() for u in allowed_links(job, profile)} | {job.url.rstrip("/").lower()}
    for key, limit in LIMITS.items():
        val = d.get(key)
        if not isinstance(val, str) or not val.strip():
            problems.append(f"{key} is missing")
            continue
        if len(val) > limit:
            problems.append(f"{key} is {len(val)} characters, limit {limit}")
        if re.search(r"[\[\]{}]|<[a-z ]+>", val):
            problems.append(f"{key} has a placeholder")
        low = val.lower()
        for phrase in BANNED:
            if phrase in low:
                problems.append(f"{key} uses the phrase '{phrase}'")
        if re.search(r"\b\d+\+?\s+years?\b", low):
            problems.append(f"{key} claims years of experience")
        for u in URL_RE.findall(val):
            if u.rstrip("/.,").lower() not in allowed:
                problems.append(f"{key} has a link that is not allowed: {u}")
    if isinstance(d.get("linkedin_note"), str) and URL_RE.search(d["linkedin_note"]):
        problems.append("linkedin_note must not have a link")
    for key in ("linkedin_dm", "email_body"):
        if isinstance(d.get(key), str) and job.url.rstrip("/").lower() not in d[key].lower():
            problems.append(f"{key} must include the job link")
    others = [u for u in allowed_links(job, profile)]
    if others and isinstance(d.get("email_body"), str) and not any(u.lower() in d["email_body"].lower() for u in others):
        problems.append("email_body must include one of the candidate links")
    return problems


def write_drafts(client, models: list[str], job: Job, research: dict | None, profile: dict) -> tuple[dict | None, list[str]]:
    """Return (drafts, problems). drafts is None if nothing acceptable could be produced."""
    r = research or {}
    cand = profile["candidate"]
    projects = [f'{p["name"]}: {p["what"]} Stack: {p["stack"]}. {p["proof"]}' for p in profile.get("projects", [])]
    facts = json.dumps({"summary": cand["summary"], "education": cand["education"], "location": cand["location"],
                        "skills": profile["skills"]["core"] + profile["skills"]["also"], "projects": projects,
                        "experience": [f'{e["role"]}, {e["org"]}' for e in profile.get("experience", [])]}, ensure_ascii=False)
    contact = r.get("contact_name") or "none given"
    prompt = PROMPT.format(
        title=job.title, company=job.company, url=job.url, summary=r.get("summary") or job.description[:400],
        why_apply=r.get("why_apply") or "not researched", requirements="; ".join(r.get("requirements") or []) or "see the job link",
        contact=contact, profile=facts, links=", ".join(allowed_links(job, profile)) or "none", name=cand["name"])

    problems: list[str] = []
    for attempt in (1, 2):
        extra = "" if attempt == 1 else "\nYour previous attempt had these problems, fix them all: " + "; ".join(problems)
        d = ask_json(client, models, prompt + extra, expect="object", grounded=False, feature="job_drafts")
        if not d:
            problems = ["Gemini returned no usable draft"]
            continue
        d = {k: _clean_dashes(v) if isinstance(v, str) else v for k, v in d.items()}
        problems = check_draft(d, job, profile)
        if not problems:
            sign = os.getenv("OUTREACH_EMAIL", "").strip()
            if sign and sign not in d["email_body"]:
                d["email_body"] = d["email_body"].rstrip() + f"\n{sign}"
            return {k: d[k].strip() for k in LIMITS}, []
    return None, problems
