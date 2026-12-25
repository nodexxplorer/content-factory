import argparse
import json
import os
import re
import requests
import gemini_manager as gm
import tempfile
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError

from model_select import resolve_configured_model
from prompts import SYSTEM_INSTRUCTION, build_generation_prompt
from schemas import ContentAssetPack
from render_assets import render_pack_to_disk
from cloud_storage import upload_pack_to_drive
from sheets_sync import (
    get_topic_queue_snapshot,
    append_scripted_seeds,
    promote_next_scripted_seed,
    fetch_queued_seeds,
    update_topic_queue_status,
    push_generated_asset,
    fetch_approved_staging_rows,
    mark_staging_row_published,
    STAGING_TAB,
)
from telegram_notifier import send_drafts_ready, process_telegram_approvals
from social_publisher import dispatch_asset_everywhere, summarize_dispatch_status
from config import AUTHOR_HANDLE, AUTHOR_NAME, FALLBACK_HASHTAGS, PILLAR_DEFAULT_HASHTAGS, PILLAR_ROTATION_ORDER

EXCLUDED_KEYWORDS = ("omni", "image", "audio", "tts", "exp")


def get_candidate_models(client: genai.Client) -> list[str]:
    configured = os.getenv("GEMINI_MODEL", "").strip()
    usable = [
        m for m in client.models.list()
        if "generateContent" in (m.supported_actions or [])
    ]
    all_ids = [m.name.replace("models/", "") for m in usable]
    models = [
        name for name in all_ids
        if "flash" in name.lower() and not any(word in name.lower() for word in EXCLUDED_KEYWORDS)
    ]
    standard = sorted([m for m in models if "lite" not in m.lower()], reverse=True)
    lite = sorted([m for m in models if "lite" in m.lower()], reverse=True)
    ranked = standard + lite
    alias_first = [m for m in ("gemini-flash-latest", "gemini-flash-lite-latest") if m in ranked]
    ranked = alias_first + [m for m in ranked if m not in alias_first]

    if configured:
        chosen, warning = resolve_configured_model(configured, all_ids)
        if warning:
            print(f"[Model] WARNING: {warning}")
        elif chosen:
            return [chosen] + [m for m in ranked if m != chosen]
    if not ranked:
        raise RuntimeError("No eligible text-generation Flash models found on this API key.")
    return ranked


def brainstorm_and_refill_backlog(
    client: genai.Client,
    candidate_models: list[str],
    min_backlog: int = 4,
    target_backlog: int = 8,
) -> int:
    """
    Check Topic_Queue Scripted count; if below `min_backlog`, use Gemini + Google Search
    to brainstorm fresh, non-duplicate topics up to `target_backlog` across the four pillars.
    """
    snapshot = get_topic_queue_snapshot()
    current_count = snapshot["scripted_count"]
    if current_count >= min_backlog:
        print(f"[Backlog] Scripted backlog healthy ({current_count} >= {min_backlog}); skipping brainstorm.")
        return 0

    needed = max(min_backlog, target_backlog - current_count)
    scripted_by_pillar = snapshot["scripted_by_pillar"]
    target_per_pillar = max(1, (target_backlog + len(PILLAR_ROTATION_ORDER) - 1) // len(PILLAR_ROTATION_ORDER))

    # Build a balanced list of pillar slots favoring underrepresented pillars
    requested_pillars: list[str] = []
    working_counts = dict(scripted_by_pillar)
    while len(requested_pillars) < needed:
        progressed = False
        for pillar in PILLAR_ROTATION_ORDER:
            if len(requested_pillars) < needed and working_counts.get(pillar, 0) < target_per_pillar:
                requested_pillars.append(pillar)
                working_counts[pillar] = working_counts.get(pillar, 0) + 1
                progressed = True
        if not progressed:
            for pillar in PILLAR_ROTATION_ORDER:
                if len(requested_pillars) < needed:
                    requested_pillars.append(pillar)

    recent_existing = snapshot["existing_topics"][-40:]
    avoid_block = "\n".join(f"- {t}" for t in recent_existing) if recent_existing else "- (none yet)"
    slot_lines = "\n".join(f"{i + 1}. {p}" for i, p in enumerate(requested_pillars))
    pillar_names = ", ".join(PILLAR_ROTATION_ORDER)

    brainstorm_prompt = (
        f"You are brainstorming {len(requested_pillars)} high-signal content seeds "
        f"for a developer and builder working across {pillar_names}.\n"
        "Search the web for current developments, real engineering bottlenecks, and timely debates in these fields.\n\n"
        f"Generate exactly 1 topic for each numbered pillar slot below:\n{slot_lines}\n\n"
        "Existing topics in the sheet (DO NOT repeat or closely overlap with any of these):\n"
        f"{avoid_block}\n\n"
        "Return ONLY a raw JSON array of objects, each with three string keys:\n"
        '- "pillar": exact pillar name from the slot list above\n'
        '- "topic": crisp, concrete observation or technical insight (1 to 2 sentences)\n'
        '- "angle": sharp contrarian or practical thesis takeaway (1 sentence)\n\n'
        "Rules: Ground every topic in real building: concrete stacks, tradeoffs, bugs, and shipped projects. "
        "Avoid generic motivational fluff and never use em-dashes."
    )

    existing_lower = {t.lower().strip() for t in snapshot["existing_topics"]}
    valid_pillars = {p.lower(): p for p in PILLAR_ROTATION_ORDER}

    attempts = [(candidate_models[0], True), (candidate_models[min(1, len(candidate_models) - 1)], False)]
    for model_name, use_search in attempts:
        try:
            cfg_kwargs = {"temperature": 0.75}
            if use_search:
                cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
            resp = gm.call("text", "brainstorm", lambda: client.models.generate_content(
                model=model_name,
                contents=brainstorm_prompt,
                config=types.GenerateContentConfig(**cfg_kwargs),
            ))
            raw_text = (resp.text or "").strip()
            json_match = re.search(r"\[.*\]", raw_text, re.DOTALL)
            if not json_match:
                continue

            items = json.loads(json_match.group(0))
            if not isinstance(items, list):
                continue

            cleaned_seeds = []
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                topic = str(item.get("topic", "")).strip()
                angle = str(item.get("angle", "")).strip()
                raw_pillar = str(item.get("pillar", "")).strip()
                pillar = valid_pillars.get(
                    raw_pillar.lower(),
                    requested_pillars[idx] if idx < len(requested_pillars) else PILLAR_ROTATION_ORDER[0],
                )
                if not topic or topic.lower() in existing_lower:
                    continue
                existing_lower.add(topic.lower())
                cleaned_seeds.append({
                    "pillar": pillar,
                    "topic": topic,
                    "angle": angle,
                })

            if cleaned_seeds:
                print(f"[Backlog] Brainstormed {len(cleaned_seeds)} fresh topic(s) using {model_name}.")
                return append_scripted_seeds(cleaned_seeds, start_seed_num=snapshot["next_seed_num"])
        except gm.QuotaExhausted as exc:
            print(f"[Backlog] {exc}")
            break
        except Exception as exc:
            print(f"[Backlog] Brainstorm attempt skipped on {model_name}: {exc}")

    print("[Backlog] Warning: could not generate new topics on this run.")
    return 0


def fetch_trending_hashtags(
    client: genai.Client, candidate_models: list[str], seed: dict
) -> dict[str, list[str]]:
    """Hashtag suggestions for a post. Uses the per-pillar defaults from config.py, with no Gemini call
    (the main generation prompt picks the best fit). This used to cost one extra request per post."""
    base = list(PILLAR_DEFAULT_HASHTAGS.get(seed.get("pillar", ""), FALLBACK_HASHTAGS))
    extras = [t for t in FALLBACK_HASHTAGS if t not in base]
    return {"linkedin": base[:5], "instagram": (base + extras)[:8]}


def generate_content_pack(
    client: genai.Client,
    candidate_models: list[str],
    seed: dict,
    trending_hashtags: dict[str, list[str]] | None = None,
) -> tuple[ContentAssetPack, str]:
    try:
        prompt = build_generation_prompt(seed, trending_hashtags)
    except TypeError:
        prompt = build_generation_prompt(seed)

    last_err = None

    max_models = max(1, int(os.getenv("GEMINI_MAX_MODELS", "2") or 2))
    tried = 0
    for model_name in gm.alive(candidate_models):
        if tried >= max_models:
            break
        tried += 1
        for attempt in range(1, 3):
            try:
                # A 429 never reaches the except block: gm.call waits once if the wait is short,
                # otherwise raises QuotaExhausted and the run stops instead of trying more models.
                response = gm.call("text", "content_pack", lambda: client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=ContentAssetPack,
                        temperature=0.7,
                    ),
                ))
                return response.parsed, model_name
            except APIError as e:
                if e.code in (500, 502, 503, 504):
                    last_err = e
                    wait_sec = 4 * attempt
                    print(
                        f"[Retry/Fallback] {model_name} returned HTTP {e.code} "
                        f"(attempt {attempt}/2). Waiting {wait_sec}s..."
                    )
                    time.sleep(wait_sec)
                    continue
                if gm.is_model_unusable(e):
                    gm.mark_dead(model_name)
                    tried -= 1  # a retired model does not use up one of the allowed tries
                    last_err = e
                    print(f"[Model Fallback] {model_name} is not available to this key. Trying the next model...")
                    break
                if e.code in (400, 403, 404):
                    # This model id is not usable with this key (or rejects the request): try the next one.
                    last_err = e
                    print(f"[Model Fallback] {model_name} returned HTTP {e.code} ({str(e)[:120]}). Trying the next model...")
                    break
                raise
        else:
            print(f"[Model Fallback] Switching away from {model_name} after repeated transient errors...")

    raise RuntimeError(f"All candidate Gemini models failed. Last error: {last_err}")


def _get_field(row, *keys, default=""):
    """Safely read a column regardless of dict key casing or object attributes."""
    if isinstance(row, dict):
        lowered = {str(k).strip().lower(): v for k, v in row.items()}
        for key in keys:
            val = lowered.get(key.lower())
            if val is not None and str(val).strip():
                return str(val).strip()
        return default
    for key in keys:
        val = getattr(row, key, None)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default


def _get_last_processed_pillar(use_local: bool = False) -> str:
    """Read the most recent pillar from Staging_Review_Hub so daily rotation never repeats back-to-back."""
    if use_local:
        return ""
    try:
        from sheets_sync import _find_col, _normalize_key, _open_spreadsheet, _staging_tab

        sh = _open_spreadsheet()
        ws = _staging_tab(sh)
        all_values = ws.get_all_values()
        if len(all_values) < 2:
            return ""
        norm_headers = [_normalize_key(h) for h in all_values[0]]
        pillar_col = _find_col(norm_headers, "pillar", "category", "content_pillar")
        if pillar_col is None:
            return ""
        for row in reversed(all_values[1:]):
            if pillar_col < len(row) and row[pillar_col].strip():
                return row[pillar_col].strip()
    except Exception:
        return ""
    return ""


def select_rotated_seeds(queued_seeds: list, last_pillar: str = "", limit: int = 1) -> list:
    """
    Select up to `limit` queued seeds while rotating round-robin across the full
    configured pillar order starting after `last_pillar`, even if `last_pillar`
    has no candidates in `queued_seeds`.
    """
    if not queued_seeds or limit <= 0:
        return []

    buckets: dict[str, list] = {}
    for seed in queued_seeds:
        pillar = _get_field(seed, "pillar", "Pillar", "category", "Category", "content_pillar") or "General"
        buckets.setdefault(pillar, []).append(seed)

    full_order = list(PILLAR_ROTATION_ORDER)
    for p in buckets:
        if p not in full_order:
            full_order.append(p)

    if last_pillar in full_order:
        start_idx = (full_order.index(last_pillar) + 1) % len(full_order)
        full_order = full_order[start_idx:] + full_order[:start_idx]

    ordered_pillars = [p for p in full_order if p in buckets]

    selected = []
    while len(selected) < limit and any(buckets.values()):
        for pillar in ordered_pillars:
            if buckets[pillar] and len(selected) < limit:
                selected.append(buckets[pillar].pop(0))

    return selected


def _resolve_pdf_for_publish(pdf_ref: str) -> str:
    """Return a local PDF path, downloading from Google Drive if `pdf_ref` is a Drive URL."""
    ref = (pdf_ref or "").strip()
    if not ref:
        return ""
    if os.path.exists(ref):
        return ref
    if not ref.startswith("http"):
        return ""

    match = re.search(r"/d/([a-zA-Z0-9_-]+)", ref) or re.search(r"[?&]id=([a-zA-Z0-9_-]+)", ref)
    if not match:
        return ""
    file_id = match.group(1)

    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaIoBaseDownload

        creds = None
        client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        refresh_token = os.getenv("GOOGLE_OAUTH_REFRESH_TOKEN", "").strip()
        sa_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()

        if client_id and client_secret and refresh_token:
            from google.oauth2.credentials import Credentials

            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
            )
        elif sa_path and os.path.exists(sa_path):
            from google.oauth2 import service_account

            creds = service_account.Credentials.from_service_account_file(
                sa_path, scopes=["https://www.googleapis.com/auth/drive.readonly"]
            )

        if not creds:
            return ""

        service = build("drive", "v3", credentials=creds)
        request = service.files().get_media(fileId=file_id)
        out_path = os.path.join(tempfile.gettempdir(), f"{file_id}.pdf")
        with open(out_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        return out_path if os.path.exists(out_path) else ""
    except Exception as exc:
        print(f"[Publish Gate] Warning: failed to download Drive PDF ({file_id}): {exc}")
        return ""


def process_approved_sheet_rows():
    tg_actions = process_telegram_approvals()
    if tg_actions["approved"] or tg_actions["skipped"]:
        print(f"[Telegram] Processed approvals: {tg_actions}")
    approved_rows = fetch_approved_staging_rows()
    if not approved_rows:
        print("[Publish Gate] No rows marked 'Approved' in Staging_Review_Hub.")
        return

    print(f"[Publish Gate] Found {len(approved_rows)} 'Approved' asset(s) to dispatch...")
    for item in approved_rows:
        local_pdf = _resolve_pdf_for_publish(item["pdf_ref"])
        payload = {
            "asset_id": item["asset_id"],
            "seed_id": item["seed_id"],
            "target_week": item["target_week"],
            "pillar": item["pillar"],
            "hook_title": item["hook_title"],
            "linkedin_post": item["linkedin_post"],
            "instagram_caption": item["instagram_caption"],
            "facebook_post": item.get("facebook_post", ""),
            "x_thread": item["x_thread"],
            "pdf_path": local_pdf,
            "pdf_url": item["pdf_ref"] if item["pdf_ref"].startswith("http") else "",
            "slide_direct_urls": item.get("slide_direct_urls", []),
            "trending_hashtags": [],
        }
        # Claim the row first so a crash or an overlapping run can never post it twice.
        prior = item.get("platform_status") or {}
        attempts = int(prior.get("attempts", 0)) + 1
        existing_platforms = prior.get("platforms")
        mark_staging_row_published(item["row_idx"], "Publishing")

        def _save_progress(results_so_far: dict, _item=item, _attempts=attempts) -> None:
            # Written after every platform, so a crash later in the run cannot lose what already went out.
            try:
                mark_staging_row_published(
                    _item["row_idx"], "Publishing",
                    platform_status={"platforms": results_so_far, "asset_id": _item["asset_id"], "attempts": _attempts},
                )
            except Exception as exc:  # noqa: BLE001
                print(f"[Publish Gate] Could not save progress: {exc}")

        try:
            dispatch_results = dispatch_asset_everywhere(
                payload, existing_platforms=existing_platforms, on_result=_save_progress
            )
        except Exception as exc:  # noqa: BLE001
            # Something may already be live. Never put the row back in the queue automatically.
            mark_staging_row_published(item["row_idx"], "Needs Attention")
            _notify_telegram(
                f"Publish crashed for {item['asset_id']}: {exc}. Some platforms may already have posted. "
                "I did not retry. Check the post, then set the row back to Approved if it should go again."
            )
            print(f"[Publish Gate] Dispatch crashed for {item['asset_id']}: {exc}")
            continue

        final_status, status_doc = summarize_dispatch_status(dispatch_results, asset_id=item["asset_id"])
        status_doc["attempts"] = attempts
        gave_up = ""
        if final_status == "Partial" and attempts >= MAX_PUBLISH_ATTEMPTS:
            # Something went out. Stop retrying the platforms that keep failing (for example a suspended account).
            final_status, gave_up = "Published", "gave up on: " + ", ".join(
                k for k, v in dispatch_results.items()
                if isinstance(v, dict) and v.get("status") not in {"published", "sent", "skipped"}
            )
        if final_status == "Published":
            mark_staging_row_published(item["row_idx"], "Published", platform_status=status_doc)
            update_topic_queue_status(item["seed_id"], new_status="Published")
            print(f"[Publish Gate] Marked {item['asset_id']} as Published. {gave_up}")
        elif final_status == "Partial":
            mark_staging_row_published(item["row_idx"], "Partial", platform_status=status_doc)
            print(f"[Publish Gate] Marked {item['asset_id']} as Partial (attempt {attempts}); failed platforms retry next run.")
        elif attempts >= MAX_PUBLISH_ATTEMPTS + 1:
            mark_staging_row_published(item["row_idx"], "Publish Failed", platform_status=status_doc)
            print(f"[Publish Gate] {item['asset_id']} failed {attempts} times. Stopped retrying.")
        else:
            mark_staging_row_published(item["row_idx"], "Approved", platform_status=status_doc)
            print(f"[Publish Gate] Nothing published for {item['asset_id']} (attempt {attempts}); kept Approved for retry.")
        _notify_telegram(
            f"Publish report for {item['asset_id']} ({item['hook_title'][:60]}): {final_status} {gave_up}\n"
            + "; ".join(f"{k}: {v.get('status','?') if isinstance(v, dict) else '?'}" for k, v in dispatch_results.items())
        )


MAX_PUBLISH_ATTEMPTS = 2


def _notify_telegram(text: str) -> None:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": text[:4000]},
            timeout=20,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[Telegram] notify failed: {exc}")


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run Cloud Thought Leadership Content Factory")
    parser.add_argument("--local", action="store_true", help="Use sample_seeds.json instead of Google Sheets")
    parser.add_argument("--no-publish", action="store_true", help="Generate drafts only without publishing")
    parser.add_argument("--publish-approved-only", action="store_true", help="Only publish rows marked Approved in Sheet")
    parser.add_argument("--telegram-only", action="store_true", help="Only process Telegram button taps and commands, then exit")
    parser.add_argument("--promote-only", action="store_true", help="Promote 1 Scripted row in Topic_Queue to Queued and exit")
    parser.add_argument("--brainstorm-only", action="store_true", help="Refill Scripted backlog if below threshold and exit")
    parser.add_argument("--check-auth", action="store_true", help="Verify configured API tokens/connections (read-only) and exit")
    args = parser.parse_args()

    if args.check_auth:
        from health_check import check_auth_health

        summary = check_auth_health()
        has_error = False
        for name, info in summary.items():
            status = info["status"].upper()
            if info["status"] == "error":
                has_error = True
            print(f"[{status:7}] {name:14} -> {info['detail']}")
        if has_error:
            raise SystemExit(1)
        return

    if args.telegram_only:
        print(f"[Telegram] {process_telegram_approvals()}")
        return

    if args.promote_only:
        promote_next_scripted_seed()
        return

    if args.publish_approved_only:
        process_approved_sheet_rows()
        return

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in environment / .env.")

    client = genai.Client(api_key=api_key)
    _cb = os.getenv("CONTENT_GEMINI_BUDGET", "").strip()
    gm.set_budget("text", int(_cb) if _cb.isdigit() else 5)
    candidate_models = get_candidate_models(client)
    print(f"Candidate Gemini models ({len(candidate_models)} available)")

    min_backlog = int(os.getenv("MIN_SCRIPTED_BACKLOG", "4").strip() or "4")
    target_backlog = int(os.getenv("TARGET_SCRIPTED_BACKLOG", "8").strip() or "8")

    if not args.local:
        brainstorm_and_refill_backlog(
            client, candidate_models, min_backlog=min_backlog, target_backlog=target_backlog
        )
        if args.brainstorm_only:
            return
        promote_next_scripted_seed()
    elif args.brainstorm_only:
        return

    # `or` (not a getenv default) so an empty GitHub secret still falls back to config.py
    author_name = os.getenv("AUTHOR_NAME", "").strip() or AUTHOR_NAME
    author_handle = os.getenv("AUTHOR_HANDLE", "").strip() or AUTHOR_HANDLE
    publish_mode = os.getenv("PUBLISH_MODE", "approval_gated").strip().lower()

    raw_seeds = fetch_queued_seeds(use_local=args.local)
    if raw_seeds:
        raw_limit = os.getenv("MAX_TOPICS_PER_RUN", "").strip()
        topic_limit = int(raw_limit) if raw_limit.isdigit() and int(raw_limit) > 0 else 1

        last_pillar = _get_last_processed_pillar(use_local=args.local)
        seeds = select_rotated_seeds(raw_seeds, last_pillar=last_pillar, limit=topic_limit)

        print(
            f"Found {len(raw_seeds)} queued seed(s); selected {len(seeds)} for this run"
            f"{f' (after pillar: {last_pillar})' if last_pillar else ''}. Starting generation..."
        )
        for idx, seed in enumerate(seeds):
            print(f"\n--- Processing {seed.get('seed_id')}: {seed.get('pillar')} ---")
            trending_tags = fetch_trending_hashtags(client, candidate_models, seed)
            try:
                pack, used_model = generate_content_pack(client, candidate_models, seed, trending_tags)
            except gm.QuotaExhausted as exc:
                print(f"[Generated] Stopping generation: {exc}")
                _notify_telegram(f"Content factory: {exc} Nothing was generated this run. Approved posts will still publish.")
                break
            print(f"[Generated] Built pack using {used_model}")
            paths = render_pack_to_disk(
                pack=pack,
                seed=seed,
                author_name=author_name,
                author_handle=author_handle,
                client=client,
            )
            print(f"[Rendered] Assets saved to {paths['folder']}")

            drive_info = {} if args.local else upload_pack_to_drive(paths)

            if not args.no_publish and publish_mode == "immediate":
                payload = {
                    "seed_id": seed.get("seed_id"),
                    "target_week": seed.get("target_week"),
                    "pillar": seed.get("pillar"),
                    "hook_title": pack.hook_title,
                    "linkedin_post": pack.linkedin_post,
                    "instagram_caption": pack.instagram_caption,
                    "facebook_post": pack.facebook_post or pack.instagram_caption,
                    "x_thread": pack.x_thread,
                    "pdf_path": paths["pdf_path"],
                    "pdf_url": drive_info.get("pdf_view_url", ""),
                    "slide_direct_urls": drive_info.get("slide_direct_urls", []),
                    "trending_hashtags": trending_tags.get("linkedin", []),
                }
                dispatch_results = dispatch_asset_everywhere(payload)
                final_status, status_doc = summarize_dispatch_status(dispatch_results)
                push_generated_asset(
                    seed,
                    pack,
                    paths,
                    drive_info,
                    approval_status=final_status,
                    use_local=args.local,
                    platform_status=status_doc,
                )
            else:
                push_generated_asset(seed, pack, paths, drive_info, approval_status="Needs Review", use_local=args.local)

            send_drafts_ready(pack, seed, paths, drive_info)

            if idx < len(seeds) - 1:
                time.sleep(5)
    else:
        print("No 'Queued' seeds found in Topic_Queue.")

    print(f"[Usage] {gm.summary()}")
    if not args.local and not args.no_publish and publish_mode == "approval_gated":
        process_approved_sheet_rows()


if __name__ == "__main__":
    main()
