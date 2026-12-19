"""Choose which carousel template to render with.

Templates live in templates/ as carousel_<name>.html. The original file
carousel_slide.html is called "slide".

CAROUSEL_TEMPLATE        a template name, or "rotate" (default)
CAROUSEL_ROTATE_EVERY    day (default) | week | month | post
CAROUSEL_TEMPLATES       optional comma list: only these, in this order
"""
import hashlib
import os
from datetime import date
from pathlib import Path

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
DEFAULT_TEMPLATE = "slide"


def list_templates(templates_dir: Path = TEMPLATES_DIR) -> list[str]:
    names = []
    for f in sorted(templates_dir.glob("carousel_*.html")):
        names.append(f.stem[len("carousel_"):])
    return names


def template_file(name: str) -> str:
    return f"carousel_{name}.html"


def _allowed(available: list[str]) -> list[str]:
    raw = os.getenv("CAROUSEL_TEMPLATES", "").strip()
    if not raw:
        return available
    wanted = [n.strip().lower() for n in raw.split(",") if n.strip()]
    picked = [n for n in wanted if n in available]
    return picked or available


def choose_template(seed_id: str = "", today: date | None = None, templates_dir: Path = TEMPLATES_DIR) -> str:
    available = list_templates(templates_dir)
    if not available:
        return DEFAULT_TEMPLATE
    forced = os.getenv("CAROUSEL_TEMPLATE", "rotate").strip().lower() or "rotate"
    if forced != "rotate":
        if forced in available:
            return forced
        print(f"[Template] '{forced}' not found (have: {', '.join(available)}). Rotating instead.")
    pool = _allowed(available)
    if len(pool) == 1:
        return pool[0]
    every = os.getenv("CAROUSEL_ROTATE_EVERY", "day").strip().lower()
    today = today or date.today()
    if every == "post":
        idx = int(hashlib.sha256(str(seed_id).encode()).hexdigest(), 16)
    elif every == "week":
        idx = today.isocalendar()[0] * 100 + today.isocalendar()[1]
    elif every == "month":
        idx = today.year * 12 + today.month
    else:
        idx = today.toordinal()
    return pool[idx % len(pool)]
