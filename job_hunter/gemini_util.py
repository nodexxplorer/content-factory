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


def ask_json(client, models: list[str], prompt: str, expect: str = "object", grounded: bool = True, tries: int = 2):
    """Try up to `tries` models in order. Returns parsed JSON or None. Never raises."""
    for model in models[:tries]:
        try:
            cfg = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())] if grounded else None,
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
