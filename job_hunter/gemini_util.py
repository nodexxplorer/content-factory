"""Small helper to ask Gemini for JSON, optionally with Google Search grounding.
Mirrors the pattern the content pipeline already uses."""
import json
import re

from google.genai import types


def parse_json_block(text: str, expect: str):
    """Pull the first JSON array/object out of a model reply. Returns None on failure."""
    pattern = r"\[.*\]" if expect == "array" else r"\{.*\}"
    m = re.search(pattern, text or "", re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, list if expect == "array" else dict) else None


def ask_json(client, models: list[str], prompt: str, expect: str = "object", grounded: bool = True,
             tries: int | None = None, feature: str = "jobs"):
    """Ask for JSON. At most `tries` models (default 2), one request each, the same search setting for all.
    A quota error (429) stops all further Gemini text calls in this run. Returns parsed JSON or None. Never raises."""
    import gemini_manager as gm

    used = 0
    for model in gm.alive(models):
        if used >= (tries or 2):
            break
        try:
            cfg = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())] if grounded else None,
                temperature=0.3,
            )
            used += 1
            resp = gm.call("text", feature, lambda: client.models.generate_content(model=model, contents=prompt, config=cfg))
            data = parse_json_block((resp.text or "").strip(), expect)
            if data is not None:
                return data
        except gm.QuotaExhausted:
            return None
        except Exception as exc:
            first = str(exc).splitlines()[0][:140] if str(exc) else type(exc).__name__
            print(f"[Jobs] Gemini call failed on {model}: {first}")
            if gm.is_model_unusable(exc):
                gm.mark_dead(model)
                used -= 1  # a retired model should not use up one of the tries
    return None


EXCLUDED_KEYWORDS = ("omni", "image", "audio", "tts", "exp")


def _prefer_aliases(ranked: list[str]) -> list[str]:
    """Moving aliases (gemini-flash-latest) never point at a retired model, so try them first when listed."""
    first = [m for m in ("gemini-flash-latest", "gemini-flash-lite-latest") if m in ranked]
    return first + [m for m in ranked if m not in first]


def candidate_models(client) -> list[str]:
    """Flash text models, newest first. A configured GEMINI_MODEL is tried first.
    Same rules as the content pipeline, without importing its heavy modules."""
    import os

    configured = (os.getenv("JOB_GEMINI_MODEL", "") or os.getenv("GEMINI_MODEL", "")).strip()
    names = [
        m.name.replace("models/", "")
        for m in client.models.list()
        if "generateContent" in (m.supported_actions or [])
        and "flash" in m.name.lower()
        and not any(w in m.name.lower() for w in EXCLUDED_KEYWORDS)
    ]
    ranked = sorted([m for m in names if "lite" not in m.lower()], reverse=True) + \
        sorted([m for m in names if "lite" in m.lower()], reverse=True)
    if configured:
        from model_select import resolve_configured_model

        all_ids = [m.name.replace("models/", "") for m in client.models.list()
                   if "generateContent" in (m.supported_actions or [])]
        chosen, warning = resolve_configured_model(configured, all_ids)
        if warning:
            print(f"[Jobs] WARNING: {warning}")
        elif chosen:
            return [chosen] + [m for m in ranked if m != chosen]
    ranked = _prefer_aliases(ranked)
    if not ranked:
        raise RuntimeError("No eligible Gemini Flash models found on this API key.")
    return ranked
