"""Generates one illustration per carousel slide with Gemini's image model.

Failures never stop a run: a slide whose image can't be made returns "" and the
template switches that slide to a text-only layout.

Env switches:
  SLIDE_IMAGES=off     skip image generation entirely
  IMAGE_MODEL=...      image model id (default gemini-2.5-flash-image)
  IMAGE_CONCURRENCY=2  how many images to request at once
"""
import base64
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from google.genai import types

DEFAULT_IMAGE_MODEL = "gemini-2.5-flash-image"

STYLE_PREFIX = (
    "Abstract futuristic tech illustration, dark moody background with deep navy and near-black tones, "
    "soft glowing accents in electric blue and violet, clean minimal composition, subtle depth and "
    "lighting, editorial quality. Portrait orientation. Absolutely no text, letters, numbers, logos "
    "or watermarks. Subject: "
)


def _enabled() -> bool:
    return os.getenv("SLIDE_IMAGES", "on").strip().lower() not in {"off", "0", "false", "no"}


def _to_jpeg_bytes(raw: bytes) -> bytes:
    """Re-encode to JPEG so slides stay small and base64 embeds stay light."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(raw)).convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=88)
        return out.getvalue()
    except Exception:
        return raw


def _request_image(client, model: str, prompt: str) -> bytes:
    try:
        config = types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio="3:4"),
        )
    except Exception:
        config = types.GenerateContentConfig(response_modalities=["IMAGE"])
    response = client.models.generate_content(model=model, contents=prompt, config=config)
    for cand in response.candidates or []:
        for part in (cand.content.parts if cand.content else []) or []:
            inline = getattr(part, "inline_data", None)
            if inline and inline.data:
                return inline.data
    raise RuntimeError("image model returned no image")


def _make_one(client, model: str, slide: dict, pillar: str, out_dir: Path) -> str:
    n = slide["slide_number"]
    target = out_dir / f"slide_{n:02d}.jpg"
    if target.exists():  # reuse on re-render
        return _uri(target)

    idea = (slide.get("image_prompt") or "").strip() or f"a visual metaphor for: {slide.get('headline', '')}"
    prompt = f"{STYLE_PREFIX}{idea} (topic area: {pillar})"

    for attempt in (1, 2):
        try:
            raw = _request_image(client, model, prompt)
            target.write_bytes(_to_jpeg_bytes(raw))
            return _uri(target)
        except Exception as exc:
            msg = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
            print(f"[Image] slide {n} attempt {attempt} failed: {msg}")
            if attempt == 1:
                time.sleep(4)
    return ""


def _uri(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def generate_slide_images(client, slides: list[dict], pillar: str, out_dir: Path) -> list[str]:
    """Return one data-URI per slide ("" where an image could not be made)."""
    if client is None or not _enabled():
        print("[Image] Slide images off. Using text layouts.")
        return [""] * len(slides)

    model = os.getenv("IMAGE_MODEL", "").strip() or DEFAULT_IMAGE_MODEL
    raw_workers = os.getenv("IMAGE_CONCURRENCY", "").strip()
    workers = int(raw_workers) if raw_workers.isdigit() and int(raw_workers) > 0 else 2
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[Image] Generating {len(slides)} slide images with {model}...")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        uris = list(pool.map(lambda s: _make_one(client, model, s, pillar, out_dir), slides))
    made = sum(1 for u in uris if u)
    print(f"[Image] {made}/{len(slides)} images ready" + ("" if made == len(slides) else " (rest use the text layout)"))
    return uris
