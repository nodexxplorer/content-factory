"""Generates one illustration per carousel slide with Gemini's image model.

Failures never stop a run: a slide whose image can't be made returns "" and the
template switches that slide to a text-only layout.

Env switches:
  SLIDE_IMAGES=off     skip image generation entirely
  IMAGE_MODEL=...      image model id (default gemini-2.5-flash-image)
  SLIDE_IMAGES_MAX=3   how many slides get an image (default 3: first, middle, last). 0 or a big number = all
  IMAGE_CONCURRENCY=1  how many images to request at once
  IMAGE_DELAY_SECONDS=4  pause between image requests
A quota error (429) stops image generation for the rest of the run instead of retrying.
"""
import base64
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from google.genai import types

import gemini_manager as gm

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
    response = gm.call("image", "slide", lambda: client.models.generate_content(model=model, contents=prompt, config=config))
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
        except gm.QuotaExhausted:
            raise
        except Exception as exc:
            msg = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
            print(f"[Image] slide {n} attempt {attempt} failed: {msg}")
            if attempt == 1:
                time.sleep(4)
    return ""


def _uri(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def pick_slide_indices(total: int, wanted: int) -> list[int]:
    """Spread `wanted` images over `total` slides, always including the first and the last."""
    if wanted <= 0 or wanted >= total:
        return list(range(total))
    if wanted == 1:
        return [0]
    return sorted({round(i * (total - 1) / (wanted - 1)) for i in range(wanted)})


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.isdigit() else default


def generate_slide_images(client, slides: list[dict], pillar: str, out_dir: Path) -> list[str]:
    """Return one data-URI per slide ("" where there is no image: not chosen, failed, or quota used up)."""
    if client is None or not _enabled():
        print("[Image] Slide images off. Using text layouts.")
        return [""] * len(slides)

    model = os.getenv("IMAGE_MODEL", "").strip() or DEFAULT_IMAGE_MODEL
    workers = max(1, _int_env("IMAGE_CONCURRENCY", 1))
    delay = _int_env("IMAGE_DELAY_SECONDS", 4)
    chosen = pick_slide_indices(len(slides), _int_env("SLIDE_IMAGES_MAX", 3))
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[Image] Generating {len(chosen)} of {len(slides)} slide images with {model} (slides {[i + 1 for i in chosen]})...")
    uris = [""] * len(slides)

    def work(i: int) -> None:
        if gm.exhausted("image"):
            return
        try:
            uris[i] = _make_one(client, model, slides[i], pillar, out_dir)
        except gm.QuotaExhausted:
            print(f"[Image] Quota used up. Slide {slides[i]['slide_number']} and the rest use the text layout.")
        if delay:
            time.sleep(delay)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(work, chosen))
    made = sum(1 for u in uris if u)
    print(f"[Image] {made}/{len(chosen)} images ready" + ("" if made == len(chosen) else " (rest use the text layout)"))
    return uris
