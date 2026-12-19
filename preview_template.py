"""Render a sample carousel with one template (or all) so you can check a new design.

  python preview_template.py              # every template
  python preview_template.py editorial    # templates/carousel_editorial.html
Output: output/_preview/<name>/ (PDF + JPGs). No API calls are made.
"""
import base64
import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright
from jinja2 import Environment, FileSystemLoader

import render_assets as ra
from template_select import TEMPLATES_DIR, list_templates, template_file


def _placeholder(path: Path, n: int) -> str:
    img = Image.new("RGB", (900, 700), (40 + n * 15 % 120, 70, 140))
    d = ImageDraw.Draw(img)
    d.ellipse((250, 150, 650, 550), outline=(255, 255, 255), width=6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def sample_slides(img_dir: Path):
    kinds = ["cover"] + ["insight"] * 6 + ["cta"]
    slides = []
    for i, k in enumerate(kinds, 1):
        s = {
            "slide_number": i, "slide_type": k, "eyebrow": f"Part {i}",
            "headline": "Sample headline that is long enough to wrap onto two lines" if i % 2 else "Short headline",
            "body": "A sample body paragraph to check spacing, line length and how the layout copes with real text. " * 2,
            "key_takeaway": "One sentence takeaway for the slide.", "image_prompt": "",
        }
        if i % 4 != 0:  # leave some slides without an image to test the text-only layout
            s["image_uri"] = _placeholder(img_dir / f"p{i}.png", i)
            s["image_alt"] = s["headline"]
        slides.append(s)
    return slides


def main(names):
    out_root = Path("output/_preview")
    names = names or list_templates()
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)))
    for name in names:
        out = out_root / name
        out.mkdir(parents=True, exist_ok=True)
        slides = sample_slides(out)
        ctx = dict(
            slides=slides, pillar="Building with AI", total_slides=len(slides),
            author_name=ra.AUTHOR_NAME, author_handle=ra.AUTHOR_HANDLE, author_tagline=ra.AUTHOR_TAGLINE,
            author_avatar_uri=ra._load_avatar_data_uri(),
            logo_uri=ra._load_logo_data_uri("nx-logo-white.png"),
            logo_light_uri=ra._load_logo_data_uri("nx-logo-white.png"),
            logo_dark_uri=ra._load_logo_data_uri("nx-logo-black.png"),
        )
        tpl = env.get_template(template_file(name))
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={"width": 1080, "height": 1350})
            page.set_content(tpl.render(**ctx), wait_until="networkidle")
            page.pdf(path=str(out / "preview.pdf"), width="1080px", height="1350px", print_background=True)
            for s in slides:
                c = dict(ctx, slides=[s])
                page.set_content(tpl.render(**c), wait_until="networkidle")
                page.screenshot(path=str(out / f"slide_{s['slide_number']:02d}.jpg"), type="jpeg",
                                clip={"x": 0, "y": 0, "width": 1080, "height": 1350})
            b.close()
        print(f"[Preview] {name}: {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
