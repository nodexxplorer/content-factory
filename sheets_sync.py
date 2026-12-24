from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import gspread

from config import DEFAULT_PILLAR, PILLAR_ROTATION_ORDER

# The only two tabs this pipeline reads and writes. Any other tabs in the
# spreadsheet are never touched. Missing tabs are created on first use.
TOPIC_QUEUE_TAB = "Topic_Queue"
STAGING_TAB = "Staging_Review_Hub"

TOPIC_QUEUE_HEADERS = ["Seed_ID", "Target_Week", "Pillar", "Topic", "Angle", "Status"]

DEFAULT_STAGING_HEADERS = [
    "Asset_ID",
    "Seed_ID",
    "Target_Week",
    "Pillar",
    "Hook_Title",
    "LinkedIn_Post",
    "Instagram_Caption",
    "Facebook_Post",
    "X_Thread",
    "PDF_Ref",
    "Approval_Status",
    "Slide_Direct_URLs",
    "Published_Date",
    "Platform_Status",
]


def _normalize_key(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(header).strip().lower()).strip("_")


def _find_col(norm_headers: list[str], *aliases: str) -> int | None:
    for i, h in enumerate(norm_headers):
        if h in aliases:
            return i
    return None


def _open_spreadsheet():
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    sa_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not sheet_id:
        raise RuntimeError("Missing GOOGLE_SHEET_ID in environment.")
    if not sa_path or not os.path.exists(sa_path):
        raise RuntimeError(f"Service account JSON not found at: {sa_path}")
    gc = gspread.service_account(filename=sa_path)
    return gc.open_by_key(sheet_id)


def _get_or_create_tab(sh, title: str, headers: list[str]):
    """Return the tab called `title`, creating it with a header row if it does not exist yet."""
    try:
        return sh.worksheet(title)
    except gspread.exceptions.WorksheetNotFound:
        ws = sh.add_worksheet(title=title, rows=1000, cols=max(len(headers), 10))
        ws.update([headers], range_name="A1")
        try:
            ws.freeze(rows=1)
        except Exception:
            pass  # cosmetic only
        print(f"[Sheets] Created missing tab '{title}' with its header row.")
        return ws


def _topic_queue_tab(sh):
    return _get_or_create_tab(sh, TOPIC_QUEUE_TAB, TOPIC_QUEUE_HEADERS)


def _staging_tab(sh):
    return _get_or_create_tab(sh, STAGING_TAB, DEFAULT_STAGING_HEADERS)


def _get_first(row_map: dict, *aliases: str, default: str = "") -> str:
    for alias in aliases:
        val = row_map.get(alias)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default


def _parse_str_list(raw_val: str, split_pattern: str = r"[\n,]+") -> list[str]:
    text = str(raw_val or "").strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in re.split(split_pattern, text) if part.strip()]


def _next_asset_id(existing_ids: list[str]) -> str:
    max_num = 0
    for val in existing_ids:
        match = re.search(r"ASSET-(\d+)", str(val), re.IGNORECASE)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"ASSET-{max_num + 1:03d}"


def get_topic_queue_snapshot() -> dict:
    """
    Inspect Topic_Queue and return current Scripted backlog counts, existing topics
    (to prevent duplicates), and the next sequential SEED-XXX number.
    """
    sh = _open_spreadsheet()
    ws = _topic_queue_tab(sh)
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return {
            "scripted_count": 0,
            "scripted_by_pillar": {p: 0 for p in PILLAR_ROTATION_ORDER},
            "existing_topics": [],
            "next_seed_num": 1,
        }

    norm_headers = [_normalize_key(h) for h in all_values[0]]
    seed_col = _find_col(norm_headers, "seed_id", "id")
    pillar_col = _find_col(norm_headers, "pillar", "category", "content_pillar")
    topic_col = _find_col(norm_headers, "topic", "title", "core_topic", "subject", "raw_idea", "raw_idea_observation")
    status_col = _find_col(norm_headers, "status", "queue_status")

    scripted_by_pillar = {p: 0 for p in PILLAR_ROTATION_ORDER}
    scripted_count = 0
    existing_topics = []
    max_seed_num = len(all_values) - 1

    for row in all_values[1:]:
        padded = row + [""] * (len(norm_headers) - len(row))
        if seed_col is not None:
            match = re.search(r"SEED-(\d+)", padded[seed_col], re.IGNORECASE)
            if match:
                max_seed_num = max(max_seed_num, int(match.group(1)))

        topic = padded[topic_col].strip() if topic_col is not None else ""
        if topic:
            existing_topics.append(topic)

        status_lower = padded[status_col].strip().lower() if status_col is not None else ""
        pillar = (padded[pillar_col].strip() if pillar_col is not None else "") or DEFAULT_PILLAR

        if status_lower == "scripted" or (status_lower == "" and topic):
            scripted_count += 1
            scripted_by_pillar[pillar] = scripted_by_pillar.get(pillar, 0) + 1

    return {
        "scripted_count": scripted_count,
        "scripted_by_pillar": scripted_by_pillar,
        "existing_topics": existing_topics,
        "next_seed_num": max_seed_num + 1,
    }


def append_scripted_seeds(new_seeds: list[dict], start_seed_num: int | None = None) -> int:
    """Append newly brainstormed topics to Topic_Queue with Status='Scripted'."""
    if not new_seeds:
        return 0

    sh = _open_spreadsheet()
    ws = _topic_queue_tab(sh)
    all_values = ws.get_all_values()

    if not all_values or not any(cell.strip() for cell in all_values[0]):
        raw_headers = list(TOPIC_QUEUE_HEADERS)
        ws.update([raw_headers], range_name="A1")
        all_values = [raw_headers]
    else:
        raw_headers = list(all_values[0])

    norm_headers = [_normalize_key(h) for h in raw_headers]

    if start_seed_num is None:
        next_num = get_topic_queue_snapshot()["next_seed_num"]
    else:
        next_num = start_seed_num

    iso_week = datetime.now(timezone.utc).strftime("%G-W%V")
    rows_to_add = []

    for offset, item in enumerate(new_seeds):
        topic = str(item.get("topic") or item.get("raw_idea") or item.get("raw_idea_observation") or "").strip()
        if not topic:
            continue
        angle = str(item.get("angle") or item.get("core_thesis") or item.get("core_thesis_angle") or "").strip()
        pillar = str(item.get("pillar") or item.get("content_pillar") or DEFAULT_PILLAR).strip()
        target_week = str(item.get("target_week") or item.get("week") or iso_week).strip()
        seed_id = f"SEED-{next_num + offset:03d}"

        field_values = {
            "seed_id": seed_id,
            "id": seed_id,
            "target_week": target_week,
            "week": target_week,
            "pillar": pillar,
            "category": pillar,
            "content_pillar": pillar,
            "topic": topic,
            "title": topic,
            "core_topic": topic,
            "subject": topic,
            "raw_idea": topic,
            "raw_idea_observation": topic,
            "angle": angle,
            "thesis": angle,
            "core_thesis": angle,
            "core_thesis_angle": angle,
            "notes": angle,
            "status": "Scripted",
            "queue_status": "Scripted",
        }
        rows_to_add.append([field_values.get(norm_h, "") for norm_h in norm_headers])

    if not rows_to_add:
        return 0

    ws.append_rows(rows_to_add, value_input_option="USER_ENTERED")
    print(f"[Sheets] Added {len(rows_to_add)} fresh 'Scripted' topic(s) to Topic_Queue.")
    return len(rows_to_add)


def promote_next_scripted_seed() -> dict | None:
    """
    Promote 1 'Scripted' row in Topic_Queue to 'Queued' using round-robin
    pillar rotation, unless a row is already 'Queued'.
    """
    sh = _open_spreadsheet()
    ws = _topic_queue_tab(sh)
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return None

    norm_headers = [_normalize_key(h) for h in all_values[0]]
    seed_col = _find_col(norm_headers, "seed_id", "id")
    pillar_col = _find_col(norm_headers, "pillar", "category", "content_pillar")
    topic_col = _find_col(norm_headers, "topic", "title", "core_topic", "subject", "raw_idea", "raw_idea_observation")
    status_col = _find_col(norm_headers, "status", "queue_status")

    if status_col is None:
        raise RuntimeError("Missing 'Status' column in Topic_Queue.")

    scripted_candidates = []
    last_pillar = ""

    for row_idx, row in enumerate(all_values[1:], start=2):
        padded = row + [""] * (len(norm_headers) - len(row))
        status = padded[status_col].strip()
        status_lower = status.lower()
        pillar = padded[pillar_col].strip() if pillar_col is not None else ""
        topic = padded[topic_col].strip() if topic_col is not None else ""
        seed_id = (
            padded[seed_col].strip()
            if (seed_col is not None and padded[seed_col].strip())
            else f"SEED-{row_idx - 1:03d}"
        )

        # Respect any row already marked Queued (including manual picks)
        if status_lower == "queued":
            print(f"[Sheets] {seed_id} is already Queued; skipping auto-promotion.")
            return None

        if status_lower in {"published", "generated"} and pillar:
            last_pillar = pillar

        # Treat 'Scripted' (or blank status with a filled topic from a Form) as backlog
        if topic and (status_lower == "scripted" or status_lower == ""):
            scripted_candidates.append({
                "row_idx": row_idx,
                "seed_id": seed_id,
                "pillar": pillar or DEFAULT_PILLAR,
                "topic": topic,
            })

    if not scripted_candidates:
        print("[Sheets] No 'Scripted' rows available to promote in Topic_Queue.")
        return None

    # Group candidates by pillar and rotate across the full configured pillar order
    buckets: dict[str, list[dict]] = {}
    for item in scripted_candidates:
        buckets.setdefault(item["pillar"], []).append(item)

    full_order = list(PILLAR_ROTATION_ORDER)
    for p in buckets:
        if p not in full_order:
            full_order.append(p)

    if last_pillar in full_order:
        start_idx = (full_order.index(last_pillar) + 1) % len(full_order)
        full_order = full_order[start_idx:] + full_order[:start_idx]

    ordered_pillars = [p for p in full_order if p in buckets]
    chosen = buckets[ordered_pillars[0]][0]

    # Backfill Seed_ID if a Google Form submission left it blank
    if seed_col is not None and not all_values[chosen["row_idx"] - 1][seed_col].strip():
        ws.update_cell(chosen["row_idx"], seed_col + 1, chosen["seed_id"])

    ws.update_cell(chosen["row_idx"], status_col + 1, "Queued")
    print(f"[Sheets] Promoted {chosen['seed_id']} ({chosen['pillar']}) from Scripted to Queued.")
    return chosen


def fetch_queued_seeds(use_local: bool = False) -> list[dict]:
    if use_local:
        local_path = Path("sample_seeds.json")
        if not local_path.exists():
            return []
        data = json.loads(local_path.read_text(encoding="utf-8"))
        seeds = data.get("seeds", data) if isinstance(data, dict) else data
        queued_local = []
        for s in seeds:
            if str(s.get("status", "Queued")).strip().lower() != "queued":
                continue
            topic = _get_first(s, "topic", "title", "core_topic", "subject", "raw_idea", "raw_idea_observation")
            if not topic:
                print(f"[Sheets/Local] Skipping {s.get('seed_id', '(unknown)')}: missing topic.")
                continue
            seed = dict(s)
            seed["topic"] = topic
            seed["raw_idea"] = _get_first(s, "raw_idea", "raw_idea_observation", "topic", "title", "core_topic", "subject")
            seed["angle"] = _get_first(s, "angle", "thesis", "core_thesis", "core_thesis_angle", "notes")
            seed["core_thesis"] = _get_first(s, "core_thesis", "core_thesis_angle", "angle", "thesis", "notes")
            seed["pillar"] = _get_first(s, "pillar", "category", "content_pillar", default=DEFAULT_PILLAR)
            queued_local.append(seed)
        return queued_local

    sh = _open_spreadsheet()
    ws = _topic_queue_tab(sh)
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return []

    norm_headers = [_normalize_key(h) for h in all_values[0]]
    queued = []
    for row_idx, row in enumerate(all_values[1:], start=2):
        padded = row + [""] * (len(norm_headers) - len(row))
        row_map = dict(zip(norm_headers, padded))
        status = _get_first(row_map, "status", "queue_status")
        if status.lower() != "queued":
            continue

        seed_id = _get_first(row_map, "seed_id", "id", default=f"SEED-{row_idx - 1:03d}")
        topic = _get_first(row_map, "topic", "title", "core_topic", "subject", "raw_idea", "raw_idea_observation")
        if not topic:
            print(f"[Sheets] Skipping {seed_id} (row {row_idx}): missing topic.")
            continue

        seed = dict(row_map)
        seed["row_idx"] = row_idx
        seed["seed_id"] = seed_id
        seed["target_week"] = _get_first(row_map, "target_week", "week")
        seed["pillar"] = _get_first(row_map, "pillar", "category", "content_pillar", default=DEFAULT_PILLAR)
        seed["topic"] = topic
        seed["raw_idea"] = _get_first(row_map, "raw_idea", "raw_idea_observation", "topic", "title", "core_topic", "subject")
        seed["angle"] = _get_first(row_map, "angle", "thesis", "core_thesis", "core_thesis_angle", "notes")
        seed["core_thesis"] = _get_first(row_map, "core_thesis", "core_thesis_angle", "angle", "thesis", "notes")
        queued.append(seed)

    return queued


def update_topic_queue_status(seed_id: str, new_status: str = "Published") -> None:
    """Update a row's status in Topic_Queue (e.g., Queued -> Generated or Published)."""
    if not seed_id:
        return
    try:
        sh = _open_spreadsheet()
        ws = _topic_queue_tab(sh)
        all_values = ws.get_all_values()
        if len(all_values) < 2:
            return
        norm_headers = [_normalize_key(h) for h in all_values[0]]
        seed_col = next((i for i, h in enumerate(norm_headers) if h in {"seed_id", "id"}), None)
        status_col = next((i for i, h in enumerate(norm_headers) if h in {"status", "queue_status"}), None)
        if seed_col is None or status_col is None:
            return

        for row_idx, row in enumerate(all_values[1:], start=2):
            cell_seed = row[seed_col].strip() if seed_col < len(row) else ""
            cell_status = row[status_col].strip().lower() if status_col < len(row) else ""
            if cell_seed == seed_id and cell_status in {"queued", "generated"}:
                ws.update_cell(row_idx, status_col + 1, new_status)
                print(f"[Sheets] Updated {seed_id} in Topic_Queue to {new_status}.")
                break
    except Exception as exc:
        print(f"[Sheets] Warning: could not update Topic_Queue status for {seed_id}: {exc}")


def push_generated_asset(
    seed: dict,
    pack,
    paths: dict,
    drive_info: dict,
    approval_status: str = "Needs Review",
    use_local: bool = False,
    platform_status: dict | None = None,
) -> str:
    slide_urls = drive_info.get("slide_direct_urls", []) if isinstance(drive_info, dict) else []
    pdf_ref = (
        (drive_info.get("pdf_view_url") if isinstance(drive_info, dict) else "")
        or paths.get("pdf_path", "")
    )
    x_thread_list = getattr(pack, "x_thread", []) or []

    if use_local:
        print(f"[Sheets/Local] Staged {seed.get('seed_id')} (status={approval_status}, slides={len(slide_urls)}).")
        return "ASSET-LOCAL"

    sh = _open_spreadsheet()
    ws = _staging_tab(sh)
    all_values = ws.get_all_values()

    if not all_values or not any(cell.strip() for cell in all_values[0]):
        raw_headers = list(DEFAULT_STAGING_HEADERS)
        ws.update([raw_headers], range_name="A1")
        all_values = [raw_headers]
    else:
        raw_headers = list(all_values[0])

    norm_headers = [_normalize_key(h) for h in raw_headers]
    for req_norm, req_header, aliases in [
        ("facebook_post", "Facebook_Post", {"facebook_post", "fb_post"}),
        ("slide_direct_urls", "Slide_Direct_URLs", {"slide_direct_urls", "slide_urls", "instagram_slides"}),
        ("published_date", "Published_Date", {"published_date", "publication_date", "published_at"}),
        ("platform_status", "Platform_Status", {"platform_status", "publish_results"}),
    ]:
        if req_norm not in norm_headers and not any(h in norm_headers for h in aliases):
            raw_headers.append(req_header)
            norm_headers.append(req_norm)
            ws.update_cell(1, len(raw_headers), req_header)

    asset_col = _find_col(norm_headers, "asset_id", "id") or 0
    existing_ids = [r[asset_col] for r in all_values[1:] if asset_col < len(r)]
    asset_id = _next_asset_id(existing_ids)
    pub_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if approval_status == "Published" else ""
    slide_urls_str = json.dumps(slide_urls) if slide_urls else ""

    field_values = {
        "asset_id": asset_id,
        "id": asset_id,
        "seed_id": str(seed.get("seed_id", "")),
        "target_week": str(seed.get("target_week", "")),
        "week": str(seed.get("target_week", "")),
        "pillar": str(seed.get("pillar", "")),
        "category": str(seed.get("pillar", "")),
        "content_pillar": str(seed.get("pillar", "")),
        "hook_title": str(getattr(pack, "hook_title", "")),
        "title": str(getattr(pack, "hook_title", "")),
        "linkedin_post": str(getattr(pack, "linkedin_post", "")),
        "linkedin_draft": str(getattr(pack, "linkedin_post", "")),
        "instagram_caption": str(getattr(pack, "instagram_caption", "")),
        "ig_caption": str(getattr(pack, "instagram_caption", "")),
        "facebook_post": str(getattr(pack, "facebook_post", "") or getattr(pack, "instagram_caption", "")),
        "fb_post": str(getattr(pack, "facebook_post", "") or getattr(pack, "instagram_caption", "")),
        "x_thread": json.dumps(x_thread_list, ensure_ascii=False),
        "twitter_thread": json.dumps(x_thread_list, ensure_ascii=False),
        "pdf_ref": str(pdf_ref),
        "pdf_url": str(pdf_ref),
        "drive_url": str(pdf_ref),
        "pdf_path": str(pdf_ref),
        "carousel_pdf": str(pdf_ref),
        "folder_url": str(drive_info.get("folder_url", "")) if isinstance(drive_info, dict) else "",
        "approval_status": approval_status,
        "status": approval_status,
        "slide_direct_urls": slide_urls_str,
        "slide_urls": slide_urls_str,
        "instagram_slides": slide_urls_str,
        "published_date": pub_date,
        "publication_date": pub_date,
        "published_at": pub_date,
        "platform_status": json.dumps(platform_status, ensure_ascii=False) if platform_status else "",
        "publish_results": json.dumps(platform_status, ensure_ascii=False) if platform_status else "",
    }

    new_row = [field_values.get(norm_h, "") for norm_h in norm_headers]
    ws.append_row(new_row, value_input_option="USER_ENTERED")
    new_row_idx = len(all_values) + 1

    queue_status = "Published" if approval_status == "Published" else "Generated"
    update_topic_queue_status(str(seed.get("seed_id", "")), new_status=queue_status)
    print(f"[Sheets] Synced {asset_id} to Staging_Review_Hub (row {new_row_idx}, status={approval_status}).")
    return asset_id


def fetch_approved_staging_rows() -> list[dict]:
    sh = _open_spreadsheet()
    ws = _staging_tab(sh)
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return []

    norm_headers = [_normalize_key(h) for h in all_values[0]]
    approved = []

    for row_idx, row in enumerate(all_values[1:], start=2):
        padded = row + [""] * (len(norm_headers) - len(row))
        row_map: dict[str, str] = {}
        for key, value in zip(norm_headers, padded):
            # If a column name appears twice, keep the one that has a value.
            if value or key not in row_map:
                row_map[key] = value
        status = _get_first(row_map, "approval_status", "status")
        if status.lower() not in {"approved", "partial"}:
            continue

        raw_platform_status = _get_first(row_map, "platform_status", "publish_results")
        try:
            platform_status = json.loads(raw_platform_status) if raw_platform_status else {}
            if not isinstance(platform_status, dict):
                platform_status = {}
        except json.JSONDecodeError:
            platform_status = {}

        raw_x = _get_first(row_map, "x_thread", "twitter_thread")
        x_thread = _parse_str_list(raw_x, split_pattern=r"\n---+\n|\n\n+")

        raw_slides = _get_first(row_map, "slide_direct_urls", "slide_urls", "instagram_slides")
        slide_direct_urls = [
            u for u in _parse_str_list(raw_slides, split_pattern=r"[\s,]+")
            if u.startswith("http")
        ]

        approved.append({
            "row_idx": row_idx,
            "asset_id": _get_first(row_map, "asset_id", "id", default=f"ROW-{row_idx}"),
            "seed_id": _get_first(row_map, "seed_id"),
            "target_week": _get_first(row_map, "target_week", "week"),
            "pillar": _get_first(row_map, "pillar", "category", "content_pillar"),
            "hook_title": _get_first(row_map, "hook_title", "title"),
            "linkedin_post": _get_first(row_map, "linkedin_post", "linkedin_draft"),
            "instagram_caption": _get_first(row_map, "instagram_caption", "ig_caption"),
            "facebook_post": _get_first(row_map, "facebook_post", "fb_post"),
            "x_thread": x_thread,
            "pdf_ref": _get_first(row_map, "pdf_ref", "pdf_url", "drive_url", "pdf_path", "carousel_pdf"),
            "slide_direct_urls": slide_direct_urls,
            "published_date": _get_first(row_map, "published_date", "publication_date", "published_at"),
            "platform_status": platform_status,
        })

    return approved


def mark_staging_row_published(
    row_idx: int,
    status_text: str = "Published",
    platform_status: dict | None = None,
) -> None:
    sh = _open_spreadsheet()
    ws = _staging_tab(sh)
    headers = ws.row_values(1)
    norm_headers = [_normalize_key(h) for h in headers]
    status_col = _find_col(norm_headers, "approval_status", "status")
    if status_col is None:
        raise RuntimeError("Could not find Approval_Status or Status column in Staging_Review_Hub.")
    ws.update_cell(row_idx, status_col + 1, status_text)

    pub_date_col = _find_col(norm_headers, "published_date", "publication_date", "published_at")
    if pub_date_col is not None and status_text.strip().lower() == "published":
        ws.update_cell(row_idx, pub_date_col + 1, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))

    plat_col = _find_col(norm_headers, "platform_status", "publish_results")
    if plat_col is not None and platform_status is not None:
        ws.update_cell(row_idx, plat_col + 1, json.dumps(platform_status, ensure_ascii=False))


def update_staging_status_by_seed(seed_id: str, new_status: str = "Approved") -> bool:
    """Update the latest Staging_Review_Hub row matching seed_id from Needs Review to new_status."""
    sh = _open_spreadsheet()
    ws = _staging_tab(sh)
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return False

    norm_headers = [_normalize_key(h) for h in all_values[0]]
    seed_col = next((i for i, h in enumerate(norm_headers) if h in {"seed_id", "id"}), None)
    status_col = next((i for i, h in enumerate(norm_headers) if h in {"approval_status", "status"}), None)
    if seed_col is None or status_col is None:
        return False

    for row_idx in range(len(all_values), 1, -1):
        row = all_values[row_idx - 1]
        cur_seed = row[seed_col].strip() if seed_col < len(row) else ""
        cur_status = row[status_col].strip().lower() if status_col < len(row) else ""
        if cur_seed == seed_id and cur_status in {"needs review", "pending", ""}:
            ws.update_cell(row_idx, status_col + 1, new_status)
            return True
    return False
