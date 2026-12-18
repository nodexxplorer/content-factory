import base64
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import sync_playwright
from schemas import ContentAssetPack
from image_gen import generate_slide_images
from config import AUTHOR_HANDLE, AUTHOR_NAME, AUTHOR_TAGLINE, DEFAULT_PILLAR

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


def _load_avatar_data_uri() -> str:
    search_dirs = [TEMPLATES_DIR, BASE_DIR]
    allowed_exts = {".jpg", ".jpeg", ".png", ".webp"}
    for folder in search_dirs:
        if not folder.exists():
            continue
        for img_path in sorted(folder.iterdir()):
            if img_path.is_file() and img_path.suffix.lower() in allowed_exts:
                stem = img_path.stem.lower()
                if stem.startswith("profile"):
                    mime = "image/png" if img_path.suffix.lower() == ".png" else "image/jpeg"
                    encoded = base64.b64encode(img_path.read_bytes()).decode("ascii")
                    print(f"[Avatar] Loaded portrait from: {img_path}")
                    return f"data:{mime};base64,{encoded}"
    print(f"[Avatar] WARNING: No profile image found. Add your photo as {TEMPLATES_DIR / 'profile.jpg'}")
    return ""


def _load_logo_data_uri(filename: str) -> str:
    logo_path = TEMPLATES_DIR / filename
    encoded = base64.b64encode(logo_path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


from template_select import DEFAULT_TEMPLATE, choose_template, template_file


def render_pack_to_disk(
    pack: ContentAssetPack,
    seed: dict,
    base_output_dir: str = "output",
    author_name: str = AUTHOR_NAME,
    author_handle: str = AUTHOR_HANDLE,
    client=None,
    template: str | None = None,
) -> dict:
    week = seed.get("target_week", "2026-W51")
    seed_id = seed.get("seed_id", "SEED")
    folder_name = f"{week}_{seed_id}_{pack.slug}"
    out_dir = Path(base_output_dir) / folder_name
    ig_dir = out_dir / "03_instagram_slides"
    ig_dir.mkdir(parents=True, exist_ok=True)

    # 1. Save structured JSON source of truth
    json_path = out_dir / "00_asset_pack.json"
    json_path.write_text(pack.model_dump_json(indent=2), encoding="utf-8")

    # 2. Save LinkedIn Post
    li_path = out_dir / "01_linkedin_post.md"
    li_path.write_text(pack.linkedin_post.strip() + "\n", encoding="utf-8")

    # 3. Save Instagram Caption
    ig_cap_path = out_dir / "03_instagram_caption.txt"
    ig_cap_path.write_text(pack.instagram_caption.strip() + "\n", encoding="utf-8")

    # 4. Save Facebook Page Post
    fb_post_path = out_dir / "06_facebook_post.txt"
    fb_text = (getattr(pack, "facebook_post", "") or pack.instagram_caption).strip()
    fb_post_path.write_text(fb_text + "\n", encoding="utf-8")

    # 4. Save X Thread
    x_path = out_dir / "04_x_thread.txt"
    x_formatted = "\n\n---\n\n".join(
        [f"[{idx + 1}/{len(pack.x_thread)}] {tweet}" for idx, tweet in enumerate(pack.x_thread)]
    )
    x_path.write_text(x_formatted + "\n", encoding="utf-8")

    # 5. Render HTML -> Multi-page LinkedIn PDF + Instagram JPEGs (Instagram Graph API requires JPEG)
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)))
    chosen = template or choose_template(str(seed.get("seed_id", "")))
    print(f"[Template] Using '{chosen}'")
    slides_dicts = [s.model_dump() for s in pack.carousel_slides]

    # Per-slide illustrations (generated once, shared by every template). A failed image falls back to a text layout.
    images_dir = out_dir / "05_slide_images"
    image_uris = generate_slide_images(client, slides_dicts, seed.get("pillar", DEFAULT_PILLAR), images_dir)
    for s_dict, uri in zip(slides_dicts, image_uris):
        if uri:
            s_dict["image_uri"] = uri
            s_dict["image_alt"] = s_dict.get("headline", "")

    def _render(template_name: str):
        template = env.get_template(template_file(template_name))
        avatar_uri = _load_avatar_data_uri()
        logo_light_uri = _load_logo_data_uri("nx-logo-white.png")
        logo_dark_uri = _load_logo_data_uri("nx-logo-black.png")

        full_html = template.render(
            slides=slides_dicts,
            pillar=seed.get("pillar", DEFAULT_PILLAR),
            total_slides=len(slides_dicts),
            author_name=author_name,
            author_handle=author_handle,
            author_tagline=AUTHOR_TAGLINE,
            author_avatar_uri=avatar_uri,
            logo_uri=logo_light_uri,
            logo_light_uri=logo_light_uri,
            logo_dark_uri=logo_dark_uri,
        )

        pdf_path = out_dir / "02_linkedin_carousel.pdf"
        slide_files = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1350})
            page.set_content(full_html, wait_until="networkidle")
            page.pdf(
                path=str(pdf_path),
                width="1080px",
                height="1350px",
                print_background=True,
                margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
            )

            for s_dict in slides_dicts:
                single_html = template.render(
                    slides=[s_dict],
                    pillar=seed.get("pillar", DEFAULT_PILLAR),
                    total_slides=len(slides_dicts),
                    author_name=author_name,
                    author_handle=author_handle,
                    author_tagline=AUTHOR_TAGLINE,
                    author_avatar_uri=avatar_uri,
                    logo_uri=logo_light_uri,
                    logo_light_uri=logo_light_uri,
                    logo_dark_uri=logo_dark_uri,
                )
                page.set_content(single_html, wait_until="networkidle")
                jpg_path = ig_dir / f"slide_{s_dict['slide_number']:02d}.jpg"
                page.screenshot(
                    path=str(jpg_path),
                    type="jpeg",
                    quality=92,
                    clip={"x": 0, "y": 0, "width": 1080, "height": 1350},
                )
                slide_files.append(str(jpg_path))

            browser.close()

        return pdf_path, slide_files

    try:
        pdf_path, slide_files = _render(chosen)
    except Exception as exc:  # noqa: BLE001
        if chosen == DEFAULT_TEMPLATE:
            raise
        print(f"[Template] '{chosen}' failed ({exc}). Falling back to '{DEFAULT_TEMPLATE}'.")
        chosen = DEFAULT_TEMPLATE
        pdf_path, slide_files = _render(chosen)

    return {
        "folder": str(out_dir),
        "template": chosen,
        "pdf_path": str(pdf_path),
        "facebook_path": str(fb_post_path),
        "ig_slides_dir": str(ig_dir),
        "slide_files": slide_files,
    }
