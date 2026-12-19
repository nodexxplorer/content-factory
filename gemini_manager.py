"""One place that guards every Gemini call.

- Counts calls per feature so each run can print what it used.
- On a 429 it waits once if Google says the wait is short, otherwise it marks that
  quota group (text or image) as used up and every later call in the run is skipped
  without touching the API. It never cycles through other models on a quota error.
"""
import os
import re
import time
from collections import Counter

MAX_WAIT_SECONDS = 60


class QuotaExhausted(RuntimeError):
    """The Gemini quota for this group is used up for now."""


_calls: Counter = Counter()
_errors: Counter = Counter()
_exhausted: dict[str, str] = {}


def reset() -> None:
    _calls.clear()
    _errors.clear()
    _exhausted.clear()
    _dead_models.clear()
    _last_call.clear()
    _budget.clear()


def is_quota_error(exc: Exception) -> bool:
    text = str(exc)
    return getattr(exc, "code", None) == 429 or "RESOURCE_EXHAUSTED" in text or "429" in text[:40]


def retry_delay(exc: Exception) -> float | None:
    text = str(exc)
    for pat in (r"retryDelay'?\"?:\s*'?\"?(\d+(?:\.\d+)?)s", r"retry in (\d+(?:\.\d+)?)s"):
        m = re.search(pat, text)
        if m:
            return float(m.group(1))
    return None


def is_daily_limit(exc: Exception) -> bool:
    return "PerDay" in str(exc) or "per day" in str(exc).lower()


def exhausted(group: str = "text") -> bool:
    return group in _exhausted


def call(group: str, feature: str, fn, max_attempts: int = 2):
    """Run fn() as one Gemini request. group: 'text' or 'image'. feature: label for the usage summary."""
    if group in _exhausted:
        raise QuotaExhausted(_exhausted[group])
    for attempt in range(1, max_attempts + 1):
        if group in _budget and _spent(group) >= _budget[group]:
            reason = f"Gemini {group} budget for this run ({_budget[group]} requests) is used. Skipping the rest to protect the daily limit."
            _exhausted[group] = reason
            print(f"[Gemini] {reason}")
            raise QuotaExhausted(reason)
        _pace(group)
        _calls[f"{group}:{feature}"] += 1
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            if not is_quota_error(exc):
                _errors[f"{group}:{feature}"] += 1
                raise
            _errors[f"{group}:{feature}:429"] += 1
            print(f"[Gemini] 429 detail: {' '.join(str(exc).split())[:600]}")
            delay = retry_delay(exc)
            if attempt < max_attempts and delay is not None and delay <= MAX_WAIT_SECONDS and not is_daily_limit(exc):
                print(f"[Gemini] {group} rate limit hit, waiting {delay:.0f}s then trying once more.")
                time.sleep(delay + 1)
                continue
            reason = (
                f"Gemini {group} quota used up ({'daily limit' if is_daily_limit(exc) else 'rate limit'}). "
                "Skipping further Gemini " + group + " calls in this run."
            )
            _exhausted[group] = reason
            print(f"[Gemini] {reason}")
            raise QuotaExhausted(reason) from exc


_dead_models: set[str] = set()
_last_call: dict[str, float] = {}
_budget: dict[str, int] = {}


def set_budget(group: str, calls: int) -> None:
    """Cap how many requests of this group the current run may make (free-tier daily limits are small)."""
    _budget[group] = calls


def _spent(group: str) -> int:
    return sum(v for k, v in _calls.items() if k.startswith(group + ":"))


def _pace(group: str) -> None:
    """Free tier allows about 5 text requests a minute. Keep a gap between requests so we never trip it."""
    gap = float(os.getenv("GEMINI_MIN_INTERVAL_SECONDS", "13" if group == "text" else "0") or 0)
    wait = _last_call.get(group, 0) + gap - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_call[group] = time.time()


def is_model_unusable(exc: Exception) -> bool:
    """404 or 'no longer available' means this model id will never work for this key."""
    t = str(exc)
    return getattr(exc, "code", None) == 404 or "NOT_FOUND" in t or "no longer available" in t


def mark_dead(model: str) -> None:
    _dead_models.add(model)


def alive(models: list[str]) -> list[str]:
    return [m for m in models if m not in _dead_models]


def summary() -> str:
    if not _calls:
        return "Gemini calls this run: 0"
    total = sum(_calls.values())
    parts = ", ".join(f"{k} {v}" for k, v in sorted(_calls.items()))
    errs = sum(_errors.values())
    extra = f"; errors {errs}" if errs else ""
    stop = f"; STOPPED: {', '.join(sorted(_exhausted))} quota" if _exhausted else ""
    return f"Gemini calls this run: {total} ({parts}){extra}{stop}"
