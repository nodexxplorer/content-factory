"""Job source adapters. Each returns a list[Job] and never raises: a source that
fails reports its error to the caller, so one broken site cannot stop a run.

These parsers follow each site's published format. They are covered by fixture
tests, but the live endpoints must be checked on a machine with normal internet."""
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from . import config as C
from .models import Job


def _clean(raw: str, limit: int = 6000) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _get(url: str, **kw) -> requests.Response:
    resp = requests.get(url, headers={"User-Agent": C.USER_AGENT}, timeout=C.HTTP_TIMEOUT, **kw)
    resp.raise_for_status()
    return resp


def _iso(value) -> datetime | None:
    if not value:
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


# ---- parsers (pure functions, easy to test) ---------------------------------

def parse_remotive(data: dict) -> list[Job]:
    jobs = []
    for j in data.get("jobs", []):
        jobs.append(Job(
            source="remotive", title=j.get("title", ""), company=j.get("company_name", ""),
            url=j.get("url", ""), location=j.get("candidate_required_location", "") or "",
            remote=True, employment_type=(j.get("job_type") or "").replace("_", " "),
            description=_clean(j.get("description", "")), posted_at=_iso(j.get("publication_date")),
            tags=list(j.get("tags") or []),
        ))
    return jobs


def parse_remoteok(data: list) -> list[Job]:
    jobs = []
    for j in data:
        if not isinstance(j, dict) or not j.get("position"):
            continue  # first element is a legal notice
        url = j.get("url") or j.get("apply_url") or ""
        jobs.append(Job(
            source="remoteok", title=j["position"], company=j.get("company", ""), url=url,
            location=j.get("location", "") or "", remote=True,
            description=_clean(j.get("description", "")), posted_at=_iso(j.get("date")),
            tags=list(j.get("tags") or []),
        ))
    return jobs


def parse_arbeitnow(data: dict) -> list[Job]:
    jobs = []
    for j in data.get("data", []):
        if not j.get("remote"):
            continue  # most listings are on-site in Germany
        jobs.append(Job(
            source="arbeitnow", title=j.get("title", ""), company=j.get("company_name", ""),
            url=j.get("url", ""), location=j.get("location", "") or "", remote=True,
            employment_type=", ".join(j.get("job_types") or []),
            description=_clean(j.get("description", "")), posted_at=_iso(j.get("created_at")),
            tags=list(j.get("tags") or []),
        ))
    return jobs


def parse_wwr_rss(xml_text: str) -> list[Job]:
    jobs = []
    root = ET.fromstring(xml_text)
    for item in root.iter("item"):
        raw_title = (item.findtext("title") or "").strip()
        company, _, title = raw_title.partition(":")
        if not title:
            company, title = "", raw_title
        try:
            posted = parsedate_to_datetime(item.findtext("pubDate") or "")
        except Exception:
            posted = None
        jobs.append(Job(
            source="weworkremotely", title=title.strip(), company=company.strip(),
            url=(item.findtext("link") or "").strip(), location=(item.findtext("region") or "").strip(),
            remote=True, description=_clean(item.findtext("description") or ""), posted_at=posted,
        ))
    return jobs


# ---- fetchers ---------------------------------------------------------------

def _remotive() -> list[Job]:
    jobs: list[Job] = []
    for category in ("software-dev", "data"):
        jobs += parse_remotive(_get("https://remotive.com/api/remote-jobs", params={"category": category}).json())
    return jobs


def _remoteok() -> list[Job]:
    return parse_remoteok(_get("https://remoteok.com/api").json())


def _arbeitnow() -> list[Job]:
    return parse_arbeitnow(_get("https://www.arbeitnow.com/api/job-board-api").json())


def _wwr() -> list[Job]:
    jobs: list[Job] = []
    for feed in ("remote-programming-jobs", "remote-front-end-programming-jobs", "remote-full-stack-programming-jobs"):
        jobs += parse_wwr_rss(_get(f"https://weworkremotely.com/categories/{feed}.rss").text)
    return jobs


SOURCES = {"remotive": _remotive, "remoteok": _remoteok, "arbeitnow": _arbeitnow, "weworkremotely": _wwr}


def fetch_all(names: list[str] | None = None) -> tuple[list[Job], dict[str, str]]:
    """Fetch every source. Returns (jobs, errors_by_source)."""
    jobs: list[Job] = []
    errors: dict[str, str] = {}
    for name, fn in SOURCES.items():
        if names and name not in names:
            continue
        try:
            got = [j for j in fn() if j.url and j.title]
            print(f"[Jobs] {name}: {len(got)} listings")
            jobs += got
        except Exception as exc:
            errors[name] = (str(exc).splitlines()[0] if str(exc) else type(exc).__name__)[:160]
            print(f"[Jobs] {name} failed: {errors[name]}")
    return jobs, errors
