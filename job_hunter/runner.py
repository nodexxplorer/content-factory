"""Phase 1-2 runner: fetch, filter, score, de-duplicate, store.

    python -m job_hunter.runner --dry-run        # print the top leads, touch nothing
    python -m job_hunter.runner                  # write new leads to the Job_Leads tab
"""
import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from . import config as C
from .matching import score_job
from .models import Assessment, Job
from .profile import load_profile
from .sources import fetch_all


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
        if a.score >= min_score:
            scored.append((job, a))
    scored.sort(key=lambda p: p[1].score, reverse=True)
    return scored[:limit], passed


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="Job Hunter: discovery and scoring")
    ap.add_argument("--dry-run", action="store_true", help="Print leads, do not read or write the sheet")
    ap.add_argument("--source", action="append", help="Only this source (repeatable)")
    ap.add_argument("--from-file", help="Read jobs from a JSON file instead of the internet")
    ap.add_argument("--limit", type=int, default=C.MAX_NEW_LEADS_PER_RUN)
    ap.add_argument("--min-score", type=int, default=C.MIN_SCORE)
    args = ap.parse_args()

    profile = load_profile()
    if args.from_file:
        jobs = [Job(**j) for j in json.loads(Path(args.from_file).read_text(encoding="utf-8"))]
        errors: dict[str, str] = {}
    else:
        jobs, errors = fetch_all(args.source)

    known: set[str] = set()
    if not args.dry_run:
        from . import store
        known = store.existing_job_ids()

    leads, passed = select_leads(jobs, profile, known, args.limit, args.min_score)
    print(f"[Jobs] fetched={len(jobs)} passed_filters={passed} new_leads={len(leads)}")
    for job, a in leads:
        print(f"  {a.score:>3} {a.band:<9} {job.title} @ {job.company}  ({a.category})\n      {job.url}")

    if not args.dry_run:
        store.append_leads(leads)
        store.log_run("discover", len(jobs), passed, len(leads), errors)
    if errors and not jobs:
        print("[Jobs] Every source failed. Check the network and the source errors above.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
