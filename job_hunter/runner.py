"""Phase 1-2 runner: fetch, filter, score, de-duplicate, store.

    python -m job_hunter.runner --dry-run        # print the top leads, touch nothing
    python -m job_hunter.runner                  # write new leads to the Job_Leads tab
"""
import argparse
import os
import json
from pathlib import Path

from dotenv import load_dotenv

from . import config as C
from .matching import score_job
from .models import Assessment, Job
from .profile import load_profile
from .sources import fetch_all
from .verify import check_listing


def select_leads(jobs: list[Job], profile: dict, known_ids: set[str], limit: int, min_score: int):
    """Score, drop rejects and low scores, de-duplicate, return the best `limit`."""
    seen_ids, seen_pairs = set(known_ids), set()
    scored: list[tuple[Job, Assessment]] = []
    passed = 0
    for job in jobs:
        a = score_job(job, profile)
        if a.rejected:
            continue
        passed += 1
        pair = (job.company.strip().lower(), job.title.strip().lower())
        if job.job_id in seen_ids or pair in seen_pairs:
            continue
        seen_ids.add(job.job_id)
        seen_pairs.add(pair)
        # Search-engine finds only have a one-line summary. Let them through a bit below the
        # cutoff, then re-score after the page is read (see finalize_leads).
        short = len(job.description) < 300
        if a.score >= min_score or (short and a.score >= min_score - 20):
            scored.append((job, a))
    scored.sort(key=lambda p: p[1].score, reverse=True)
    return scored[:limit], passed


def add_drafts(leads, writer):
    """Attach outreach drafts to each lead. `writer(job, research)` returns (drafts, problems)."""
    for job, a, extra in leads:
        drafts, problems = writer(job, extra.get("research"))
        extra["drafts"], extra["draft_problems"] = drafts, problems
    return leads


def finalize_leads(candidates, limit, profile, verify=check_listing, research=None, min_score=C.MIN_SCORE):
    """Check each candidate's link, re-score it with the page text, research it, and drop
    dead, low-scoring or suspicious ones. Returns (job, assessment, extra), best first."""
    out = []
    for job, a in candidates:
        if len(out) >= limit:
            break
        state, note, page_text = verify(job)
        if state == "dead":
            print(f"[Jobs] dropped {job.title} @ {job.company}: {note}")
            continue
        if page_text and len(job.description) < 300:
            job.description = f"{job.description} {page_text[:6000]}".strip()
            a = score_job(job, profile)
        if a.rejected or a.score < min_score:
            print(f"[Jobs] dropped {job.title} @ {job.company}: {a.rejected or f'score {a.score} after reading the page'}")
            continue
        data = research(job, profile, page_text) if research else None
        if data and data["legitimacy"] == "suspicious":
            print(f"[Jobs] dropped {job.title} @ {job.company}: looks suspicious ({'; '.join(data['flags'])})")
            continue
        out.append((job, a, {"link_state": state, "link_note": note, "research": data}))
    out.sort(key=lambda t: t[1].score, reverse=True)
    return out


def _gemini():
    """Return (client, models) or (None, []) when there is no key or Gemini is unreachable."""
    import os
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None, []
    try:
        from google import genai
        from .gemini_util import candidate_models
        client = genai.Client(api_key=key)
        return client, candidate_models(client)
    except Exception as exc:
        print(f"[Jobs] Gemini unavailable, continuing without it: {str(exc).splitlines()[0][:140]}")
        return None, []


def main() -> int:
    load_dotenv()
    import gemini_manager as gm
    _b = os.getenv("JOB_GEMINI_BUDGET", "").strip()
    gm.set_budget("text", int(_b) if _b.isdigit() else 8)
    ap = argparse.ArgumentParser(description="Job Hunter: discovery and scoring")
    ap.add_argument("--dry-run", action="store_true", help="Print leads, do not read or write the sheet")
    ap.add_argument("--source", action="append", help="Only this source (repeatable)")
    ap.add_argument("--from-file", help="Read jobs from a JSON file instead of the internet")
    ap.add_argument("--no-ai", action="store_true", help="Skip Gemini web search and company research")
    ap.add_argument("--no-verify", action="store_true", help="Skip opening each link to check it is live")
    ap.add_argument("--limit", type=int, default=C.MAX_NEW_LEADS_PER_RUN)
    ap.add_argument("--min-score", type=int, default=C.MIN_SCORE)
    args = ap.parse_args()

    # Scheduled runs obey the Telegram on/off switch. A run you start by hand always goes ahead.
    if os.getenv("GITHUB_EVENT_NAME", "") == "schedule":
        from .switch import is_enabled

        if not is_enabled():
            print("[Jobs] Job Hunter is switched OFF (send /jobs_on in Telegram). Nothing to do, no Gemini calls made.")
            return 0

    profile = load_profile()
    if args.from_file:
        jobs = [Job(**j) for j in json.loads(Path(args.from_file).read_text(encoding="utf-8"))]
        errors: dict[str, str] = {}
    else:
        jobs, errors = fetch_all(args.source)

    client, models = (None, []) if args.no_ai else _gemini()
    if client and not args.from_file:
        from .web_search import discover_with_gemini
        found, search_errors = discover_with_gemini(client, models)
        jobs += found
        errors.update(search_errors)

    known: set[str] = set()
    if not args.dry_run:
        from . import store
        known = store.existing_job_ids()

    # Take extra candidates: some will fail the link check or the scam check.
    candidates, passed = select_leads(jobs, profile, known, args.limit * 3, args.min_score)
    verify = (lambda j: ("ok", "link not checked (--no-verify)", "")) if args.no_verify else check_listing
    research = None
    if client:
        from .research import research_lead
        research = lambda j, p, text: research_lead(client, models, j, p, text)
    leads = finalize_leads(candidates, args.limit, profile, verify=verify, research=research, min_score=args.min_score)
    if client:
        from .drafts import write_drafts
        add_drafts(leads, lambda j, r: write_drafts(client, models, j, r, profile))
    print(f"[Jobs] fetched={len(jobs)} passed_filters={passed} new_leads={len(leads)}")
    for job, a, extra in leads:
        r = extra.get("research") or {}
        print(f"  {a.score:>3} {a.band:<9} {job.title} @ {job.company}  ({a.category})  [{extra['link_note']}]\n      {job.url}")
        if r.get("summary"):
            print(f"      {r['summary']}")
        if extra.get("drafts"):
            print(f"      LinkedIn note: {extra['drafts']['linkedin_note']}")
        elif extra.get("draft_problems"):
            print(f"      (no draft: {'; '.join(extra['draft_problems'][:2])})")

    import gemini_manager as gm
    print(f"[Usage] {gm.summary()}")
    if gm.exhausted("text"):
        errors["gemini"] = "quota used up, some leads have no research or drafts"

    if not args.dry_run:
        store.append_leads(leads)
        store.log_run("discover", len(jobs), passed, len(leads), errors)
        from . import notify
        notify.send_digest(leads, errors)
    if errors and not jobs:
        print("[Jobs] Every source failed. Check the network and the source errors above.")
        if not args.dry_run:
            from . import notify
            notify.send_alert("Every job source failed in this run: " + "; ".join(f"{k}: {v}" for k, v in errors.items()))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
