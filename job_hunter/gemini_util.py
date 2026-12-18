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


def ask_json(client, models: list[str], prompt: str, expect: str = "object", grounded: bool = True, tries: int | None = None):
    """Try models in order (falling back to ungrounded if grounded hits quota). Returns parsed JSON or None."""
    target_models = models if tries is None else models[:tries]
    attempts = ([(m, True) for m in target_models[:3]] + [(m, False) for m in target_models]) if grounded else [(m, False) for m in target_models]

    for model, use_search in attempts:
        try:
            cfg = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())] if use_search else None,
                temperature=0.3,
            )
            resp = client.models.generate_content(model=model, contents=prompt, config=cfg)
            data = parse_json_block((resp.text or "").strip(), expect)
            if data is not None:
                return data
        except Exception as exc:
            first = str(exc).splitlines()[0][:140] if str(exc) else type(exc).__name__
            print(f"[Jobs] Gemini call failed on {model}: {first}")
    return None


EXCLUDED_KEYWORDS = ("omni", "image", "audio", "tts", "exp")


def candidate_models(client) -> list[str]:
    """Flash text models, newest first. A configured GEMINI_MODEL is tried first.
    Same rules as the content pipeline, without importing its heavy modules."""
    import os

    configured = os.getenv("GEMINI_MODEL", "").strip()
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
        return [configured] + [m for m in ranked if m != configured]
    if not ranked:
        raise RuntimeError("No eligible Gemini Flash models found on this API key.")
    return ranked
