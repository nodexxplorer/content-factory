"""Pick which Gemini model names to try, and never let a bad GEMINI_MODEL crash a run."""
import re


def slugify_model(name: str) -> str:
    """'Gemini 3.5 Flash Lite' -> 'gemini-3.5-flash-lite'; real ids pass through unchanged."""
    name = (name or "").strip().replace("models/", "")
    return re.sub(r"\s+", "-", name).lower()


def resolve_configured_model(configured: str, available: list[str]) -> tuple[str, str]:
    """Return (model_id, warning). model_id is '' when the configured value is not usable.
    Accepts exact ids and display names typed with spaces or different capitalisation."""
    configured = (configured or "").strip()
    if not configured:
        return "", ""
    by_lower = {m.lower(): m for m in available}
    for candidate in (configured.replace("models/", ""), slugify_model(configured)):
        if candidate.lower() in by_lower:
            return by_lower[candidate.lower()], ""
    return "", (
        f"GEMINI_MODEL '{configured}' is not a model id this API key can use, so it is ignored. "
        f"Use an id such as '{available[0] if available else 'gemini-2.5-flash'}', or leave GEMINI_MODEL empty."
    )
