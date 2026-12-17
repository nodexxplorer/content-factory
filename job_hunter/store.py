"""Job tabs inside the existing Google Sheet. Reuses the content factory's sheet
helpers, and never touches Topic_Queue, Staging_Review_Hub or any other tab."""
from datetime import timedelta

from sheets_sync import _get_or_create_tab, _open_spreadsheet

from . import config as C
from .matching import Assessment
from .models import Job, utcnow

LEAD_HEADERS = [
    "Job_ID", "Found_At", "Source", "Title", "Company", "Location", "Employment_Type",
    "Category", "Score", "Band", "Why_It_Matches", "Job_URL", "Status",
    # Filled by later phases (company research and drafts):
    "Company_Summary", "Contact_Name", "Contact_Email", "Contact_URL",
    "LinkedIn_DM", "Email_Subject", "Email_Body", "Follow_Up_On", "Notes",
    "LinkedIn_Note", "Follow_Up_Message",
]
RUN_HEADERS = ["Run_At", "Mode", "Fetched", "Passed_Filters", "New_Leads", "Source_Errors"]

# Status values: New -> Drafted -> Approved -> Sent / Applied / Replied, or Skipped.


def _tabs():
    sh = _open_spreadsheet()
    return _get_or_create_tab(sh, C.JOB_LEADS_TAB, LEAD_HEADERS), _get_or_create_tab(sh, C.JOB_RUNS_TAB, RUN_HEADERS)


def existing_job_ids() -> set[str]:
    leads, _ = _tabs()
    return {v.strip() for v in leads.col_values(1)[1:] if v.strip()}


def _notes(extra: dict) -> str:
    r = extra.get("research") or {}
    parts = []
    if r.get("requirements"):
        parts.append("Requirements: " + "; ".join(r["requirements"]))
    if r.get("match_notes"):
        parts.append("Fit: " + r["match_notes"])
    if r.get("tech"):
        parts.append("Tech: " + ", ".join(r["tech"]))
    parts.append("Legitimacy: " + (r.get("legitimacy") or "not researched"))
    if r.get("flags"):
        parts.append("Flags: " + "; ".join(r["flags"]))
    if extra.get("draft_problems"):
        parts.append("Draft not written: " + "; ".join(extra["draft_problems"][:3]))
    parts.append("Link: " + (extra.get("link_note") or "not checked"))
    return " | ".join(parts)


def lead_row(job: Job, a: Assessment, extra: dict | None = None) -> list[str]:
    extra = extra or {}
    r = extra.get("research") or {}
    d = extra.get("drafts") or {}
    row = {h: "" for h in LEAD_HEADERS}
    row.update({
        "Job_ID": job.job_id, "Found_At": utcnow().strftime("%Y-%m-%d %H:%M"), "Source": job.source,
        "Title": job.title, "Company": job.company, "Location": job.location,
        "Employment_Type": job.employment_type, "Category": a.category, "Score": str(a.score),
        "Band": a.band, "Why_It_Matches": "; ".join(a.reasons), "Job_URL": job.url,
        "Status": "Drafted" if d else "New",
        "LinkedIn_Note": d.get("linkedin_note", ""), "LinkedIn_DM": d.get("linkedin_dm", ""),
        "Email_Subject": d.get("email_subject", ""), "Email_Body": d.get("email_body", ""),
        "Follow_Up_Message": d.get("follow_up", ""),
        "Follow_Up_On": (utcnow() + timedelta(days=7)).strftime("%Y-%m-%d"),
        "Company_Summary": (r.get("summary", "") + (" Why apply: " + r["why_apply"] if r.get("why_apply") else "")).strip(),
        "Contact_Name": r.get("contact_name", ""), "Contact_Email": r.get("contact_email", ""),
        "Contact_URL": r.get("contact_url", ""), "Notes": _notes(extra),
    })
    return [row[h] for h in LEAD_HEADERS]


def append_leads(items: list[tuple]) -> int:
    """items are (job, assessment) or (job, assessment, extra)."""
    if not items:
        return 0
    leads, _ = _tabs()
    leads.append_rows([lead_row(*it) for it in items], value_input_option="USER_ENTERED")
    return len(items)


def log_run(mode: str, fetched: int, passed: int, new: int, errors: dict[str, str]) -> None:
    _, runs = _tabs()
    err = "; ".join(f"{k}: {v}" for k, v in errors.items())
    runs.append_row([utcnow().strftime("%Y-%m-%d %H:%M"), mode, fetched, passed, new, err], value_input_option="USER_ENTERED")
