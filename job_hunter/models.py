import hashlib
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field


def canonical_url(url: str) -> str:
    """Strip query string, fragment and trailing slash so one job has one URL."""
    parts = urlsplit((url or "").strip())
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def make_job_id(url: str) -> str:
    return hashlib.sha1(canonical_url(url).encode("utf-8")).hexdigest()[:12]


class Job(BaseModel):
    source: str
    title: str
    company: str
    url: str
    location: str = ""
    remote: bool | None = None
    employment_type: str = ""
    description: str = ""
    posted_at: datetime | None = None
    tags: list[str] = Field(default_factory=list)

    @property
    def job_id(self) -> str:
        return make_job_id(self.url)


class Assessment(BaseModel):
    job_id: str
    category: str = ""
    score: int = 0
    band: str = "Low"
    reasons: list[str] = Field(default_factory=list)
    rejected: str = ""  # non-empty = failed a hard filter, with the reason


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
