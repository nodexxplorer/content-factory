"""Stage 1: hard filters. Stage 2: a 0-100 relevance score.
Everything here is plain code so it is cheap and predictable. Gemini is only used
later, on the few jobs that pass, for company research and drafts."""
import re
from datetime import datetime, timezone

from . import config as C
from .models import Assessment, Job
from .profile import profile_skills


def _text(job: Job) -> str:
    return f"{job.title}\n{job.location}\n{' '.join(job.tags)}\n{job.description}".lower()


def _family(job: Job) -> str:
    title = f"{job.title} {' '.join(job.tags)}".lower()
    best, best_hits = "", 0
    for family, words in C.ROLE_FAMILIES.items():
        hits = sum(1 for w in words if w in title)
        if hits > best_hits:
            best, best_hits = family, hits
    return best


def _years_required(text: str) -> int:
    """Largest 'N years' figure that sits next to the word experience."""
    found = [
        int(m.group(1))
        for m in re.finditer(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?years?[^.\n]{0,40}experience", text)
    ]
    return max(found) if found else 0


def hard_filter(job: Job) -> str:
    """Return '' if the job may proceed, otherwise the reason it was dropped."""
    title = job.title.lower()
    text = _text(job)
    if not _family(job):
        return "title not in a target role family"
    if not re.search(C.TECH_TITLE_PATTERN, title):
        return "title is not a technical role"
    if re.search(C.SENIOR_TITLE_PATTERN, title) and not re.search(C.JUNIOR_PATTERN, title):
        return "title is senior level"
    if _years_required(text) >= 4 and not re.search(C.JUNIOR_PATTERN, title):
        return f"asks for {_years_required(text)}+ years of experience"
    loc = f"{job.location} {job.title}".lower()
    if re.search(C.LOCATION_BLOCK_PATTERN, text) and not any(w in loc for w in C.LOCATION_OK_WORDS):
        return "location restricted to another region"
    if job.remote is False and not any(w in loc for w in ("nigeria", "lagos", "abuja", "uyo", "port harcourt")):
        return "on-site outside Nigeria"
    return ""


def _location_points(job: Job) -> tuple[int, str]:
    loc = f"{job.location}".lower()
    full = C.WEIGHTS["location"]
    if any(w in loc for w in ("nigeria", "lagos", "abuja", "uyo", "worldwide", "anywhere", "global")):
        return full, "open to Nigeria or worldwide"
    if any(w in loc for w in ("africa", "emea")):
        return int(full * 0.8), "open to Africa/EMEA"
    if job.remote:
        return int(full * 0.5), "remote, location not stated"
    return int(full * 0.3), "location unclear"


def _recency_points(posted: datetime | None) -> int:
    w = C.WEIGHTS["recency"]
    if posted is None:
        return int(w * 0.4)
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=timezone.utc)
    days = (datetime.now(timezone.utc) - posted).days
    if days <= 2:
        return w
    if days <= 7:
        return int(w * 0.7)
    if days <= 14:
        return int(w * 0.4)
    return int(w * 0.1)


def score_job(job: Job, profile: dict) -> Assessment:
    reason = hard_filter(job)
    if reason:
        return Assessment(job_id=job.job_id, rejected=reason)

    text = _text(job)
    title = job.title.lower()
    reasons: list[str] = []

    skills = profile_skills(profile)
    hit = [s for s in skills if re.search(rf"(?<![a-z]){re.escape(s.lower())}(?![a-z])", text)]
    skill_pts = min(C.WEIGHTS["skills"], int(C.WEIGHTS["skills"] * min(len(hit), 5) / 5))
    if hit:
        reasons.append("skills: " + ", ".join(hit[:6]))

    family = _family(job)
    role_pts = C.WEIGHTS["role"] if any(r.lower() in title for r in profile["roles"]["primary"]) else int(C.WEIGHTS["role"] * 0.8)
    reasons.append(f"role family: {family}")

    full = C.WEIGHTS["experience"]
    years = _years_required(text)
    if re.search(C.JUNIOR_PATTERN, title):
        exp_pts = full
        reasons.append("entry-level or internship title")
    elif years == 0:
        exp_pts = int(full * 0.6)
    elif years <= 2:
        exp_pts = int(full * 0.8)
        reasons.append(f"asks for about {years} years")
    else:
        exp_pts = int(full * 0.3)
        reasons.append(f"asks for {years} years")

    loc_pts, loc_reason = _location_points(job)
    reasons.append(loc_reason)

    score = skill_pts + role_pts + exp_pts + loc_pts + _recency_points(job.posted_at)
    score = max(0, min(100, score))
    band = "Strong" if score >= C.STRONG_SCORE else "Potential" if score >= C.MIN_SCORE else "Low"
    return Assessment(job_id=job.job_id, category=family, score=score, band=band, reasons=reasons)
