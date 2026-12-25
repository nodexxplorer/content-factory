import json
import os
import re
import time
from pathlib import Path
import requests
from requests_oauthlib import OAuth1

from config import FALLBACK_HASHTAGS, PILLAR_DEFAULT_HASHTAGS

_HASHTAG_RE = re.compile(r"(?<!\w)#[A-Za-z][A-Za-z0-9_]*")
_LITTLE_TEXT_RESERVED_RE = re.compile(r"([\\|{}@\[\]()<>*_~]|#(?![A-Za-z0-9_]))")


def _escape_linkedin_little_text(text: str) -> str:
    """Escape LinkedIn Little Text Format reserved characters without breaking clickable #hashtags."""
    return _LITTLE_TEXT_RESERVED_RE.sub(lambda m: f"\\{m.group(1)}", text)


def _ensure_linkedin_hashtags(
    commentary: str,
    trending_hashtags: list[str] | None = None,
    fallback_caption: str = "",
    pillar: str = "",
    max_tags: int = 5,
) -> str:
    body = (commentary or "").strip()
    existing = _HASHTAG_RE.findall(body)
    if len(existing) >= 2:
        return body

    seen = {e.lower() for e in existing}
    candidates: list[str] = []

    for source_tags in [
        trending_hashtags or [],
        _HASHTAG_RE.findall(fallback_caption or ""),
        PILLAR_DEFAULT_HASHTAGS.get(pillar, FALLBACK_HASHTAGS),
    ]:
        for tag in source_tags:
            clean_tag = tag if tag.startswith("#") else f"#{tag}"
            if clean_tag.lower() not in seen:
                candidates.append(clean_tag)
                seen.add(clean_tag.lower())

    needed = max(0, max_tags - len(existing))
    tags_to_add = candidates[:needed]
    return f"{body}\n\n{' '.join(tags_to_add)}" if tags_to_add else body


def publish_to_webhook(payload: dict) -> dict:
    webhook_url = os.getenv("PUBLISH_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return {"status": "skipped", "reason": "PUBLISH_WEBHOOK_URL not configured"}
    resp = requests.post(webhook_url, json=payload, timeout=30)
    if resp.ok:
        return {"status": "sent", "code": resp.status_code}
    return {"status": "error", "code": resp.status_code, "detail": resp.text[:300]}


def publish_to_linkedin(
    commentary: str,
    pdf_path: str,
    title: str,
    trending_hashtags: list[str] | None = None,
    fallback_caption: str = "",
    pillar: str = "",
) -> dict:
    token = os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip()
    person_urn = os.getenv("LINKEDIN_PERSON_URN", "").strip()
    api_version = os.getenv("LINKEDIN_API_VERSION", "").strip() or "202611"
    if not token or not person_urn:
        return {"status": "skipped", "reason": "LINKEDIN_ACCESS_TOKEN or LINKEDIN_PERSON_URN not set"}

    if not person_urn.startswith("urn:li:"):
        person_urn = f"urn:li:person:{person_urn}"

    enriched_text = _ensure_linkedin_hashtags(
        commentary=commentary,
        trending_hashtags=trending_hashtags,
        fallback_caption=fallback_caption,
        pillar=pillar,
    )
    safe_commentary = _escape_linkedin_little_text(enriched_text)

    headers = {
        "Authorization": f"Bearer {token}",
        "Linkedin-Version": api_version,
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }

    # Step 1: Initialize PDF document upload
    init_resp = requests.post(
        "https://api.linkedin.com/rest/documents?action=initializeUpload",
        headers=headers,
        json={"initializeUploadRequest": {"owner": person_urn}},
        timeout=30,
    )
    if not init_resp.ok:
        return {"status": "error", "step": "initializeUpload", "detail": init_resp.text[:300]}

    value = init_resp.json().get("value", {})
    upload_url = value["uploadUrl"]
    doc_urn = value["document"]

    # Step 2: Upload binary PDF bytes
    pdf_bytes = Path(pdf_path).read_bytes()
    put_resp = requests.put(
        upload_url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/pdf"},
        data=pdf_bytes,
        timeout=60,
    )
    if not put_resp.ok:
        return {"status": "error", "step": "uploadPdf", "detail": put_resp.text[:300]}

    # Step 3: Publish carousel post referencing the document URN
    post_body = {
        "author": person_urn,
        "commentary": safe_commentary,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": {
            "media": {
                "title": title[:120],
                "id": doc_urn,
            }
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    post_resp = requests.post(
        "https://api.linkedin.com/rest/posts",
        headers=headers,
        json=post_body,
        timeout=30,
    )
    if post_resp.ok:
        return {"status": "published", "post_id": post_resp.headers.get("x-restli-id", "")}
    return {"status": "error", "step": "createPost", "detail": post_resp.text[:300]}


def _wait_for_ig_container(
    container_id: str,
    access_token: str,
    graph_version: str,
    timeout: int = 60,
    interval: int = 4,
) -> None:
    status_url = f"https://graph.facebook.com/{graph_version}/{container_id}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = requests.get(
            status_url,
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=30,
        )
        data = resp.json()
        code = data.get("status_code")
        if code == "FINISHED":
            return
        if code in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Instagram container {container_id} failed: {data}")
        time.sleep(interval)
    raise TimeoutError(f"Instagram container {container_id} not ready after {timeout}s")


def publish_to_instagram_carousel(caption: str, slide_urls: list[str]) -> dict:
    token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    graph_ver = os.getenv("INSTAGRAM_GRAPH_VERSION", "").strip() or "v26.0"
    if not token or not ig_user_id:
        return {"status": "skipped", "reason": "INSTAGRAM_ACCESS_TOKEN or INSTAGRAM_USER_ID not set"}
    if len(slide_urls) < 2:
        return {"status": "skipped", "reason": "Need at least 2 public slide URLs for IG carousel"}

    base = f"https://graph.facebook.com/{graph_ver}/{ig_user_id}"
    child_ids = []

    # Step 1: Create child containers for each slide JPEG
    for url in slide_urls[:10]:
        r = requests.post(
            f"{base}/media",
            data={
                "image_url": url,
                "is_carousel_item": "true",
                "access_token": token,
            },
            timeout=30,
        )
        if not r.ok:
            return {"status": "error", "step": "child_container", "detail": r.text[:300]}
        child_ids.append(r.json()["id"])

    # Step 2: Poll child containers until FINISHED
    try:
        for cid in child_ids:
            _wait_for_ig_container(cid, token, graph_ver)
    except (RuntimeError, TimeoutError) as exc:
        return {"status": "error", "step": "child_processing", "detail": str(exc)[:300]}

    # Step 3: Create parent CAROUSEL container
    parent_resp = requests.post(
        f"{base}/media",
        data={
            "media_type": "CAROUSEL",
            "children": ",".join(child_ids),
            "caption": caption,
            "access_token": token,
        },
        timeout=30,
    )
    if not parent_resp.ok:
        return {"status": "error", "step": "parent_container", "detail": parent_resp.text[:300]}
    parent_id = parent_resp.json()["id"]

    # Step 4: Poll parent CAROUSEL container until FINISHED before publishing
    try:
        _wait_for_ig_container(parent_id, token, graph_ver)
    except (RuntimeError, TimeoutError) as exc:
        return {"status": "error", "step": "parent_processing", "detail": str(exc)[:300]}

    # Step 5: Publish parent container
    pub_resp = requests.post(
        f"{base}/media_publish",
        data={"creation_id": parent_id, "access_token": token},
        timeout=30,
    )
    if pub_resp.ok:
        return {"status": "published", "media_id": pub_resp.json().get("id", "")}
    return {"status": "error", "step": "media_publish", "detail": pub_resp.text[:300]}


def publish_to_facebook_page(
    message: str,
    slide_urls: list[str] | None = None,
    slide_paths: list[str] | None = None,
) -> dict:
    """Publish a text or multi-photo post to a Facebook Page via the Meta Graph API."""
    token = os.getenv("FACEBOOK_ACCESS_TOKEN", "").strip()
    page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    graph_ver = os.getenv("FACEBOOK_GRAPH_VERSION", "").strip() or "v26.0"
    if not token or not page_id:
        return {"status": "skipped", "reason": "FACEBOOK_ACCESS_TOKEN or FACEBOOK_PAGE_ID not set"}

    base = f"https://graph.facebook.com/{graph_ver}/{page_id}"
    attached_media = []
    urls = list(slide_urls or [])[:10]
    local_files = [Path(p) for p in (slide_paths or []) if Path(p).is_file()][:10]

    if not urls and local_files:
        imgbb_key = os.getenv("IMGBB_API_KEY", "").strip()
        if imgbb_key:
            try:
                from cloud_storage import _upload_to_imgbb

                urls = [_upload_to_imgbb(p, imgbb_key) for p in local_files]
            except Exception as exc:
                print(f"[Publisher] ImgBB upload failed ({exc}); falling back to direct Facebook upload")
                urls = []

    if urls:
        for url in urls:
            photo_resp = requests.post(
                f"{base}/photos",
                data={"url": url, "published": "false", "access_token": token},
                timeout=30,
            )
            if not photo_resp.ok:
                return {"status": "error", "step": "upload_photo", "detail": photo_resp.text[:300]}
            attached_media.append({"media_fbid": photo_resp.json()["id"]})
    else:
        for img_path in local_files:
            with img_path.open("rb") as fh:
                photo_resp = requests.post(
                    f"{base}/photos",
                    data={"published": "false", "access_token": token},
                    files={"source": fh},
                    timeout=120,
                )
            if not photo_resp.ok:
                return {"status": "error", "step": "upload_photo", "detail": photo_resp.text[:300]}
            attached_media.append({"media_fbid": photo_resp.json()["id"]})

    feed_payload: dict = {"message": message, "access_token": token}
    if attached_media:
        feed_payload["attached_media"] = attached_media

    feed_resp = requests.post(f"{base}/feed", json=feed_payload, timeout=30)
    if feed_resp.ok:
        return {"status": "published", "post_id": feed_resp.json().get("id", ""), "photos": len(attached_media)}
    return {"status": "error", "step": "create_feed_post", "detail": feed_resp.text[:300]}


def publish_to_x_thread(tweets: list[str]) -> dict:
    api_key = os.getenv("X_API_KEY", "").strip()
    api_secret = os.getenv("X_API_SECRET", "").strip()
    access_token = os.getenv("X_ACCESS_TOKEN", "").strip()
    access_secret = os.getenv("X_ACCESS_TOKEN_SECRET", "").strip()
    if not all([api_key, api_secret, access_token, access_secret]):
        return {"status": "skipped", "reason": "X API OAuth 1.0a credentials not set"}

    auth = OAuth1(api_key, api_secret, access_token, access_secret)
    url = "https://api.twitter.com/2/tweets"
    prev_id = None
    posted_ids = []

    for tweet_text in tweets:
        body = {"text": tweet_text[:280]}
        if prev_id:
            body["reply"] = {"in_reply_to_tweet_id": prev_id}
        resp = requests.post(url, auth=auth, json=body, timeout=20)
        if not resp.ok:
            return {"status": "error", "posted_so_far": posted_ids, "detail": resp.text[:300]}
        prev_id = resp.json()["data"]["id"]
        posted_ids.append(prev_id)
        time.sleep(1)

    return {"status": "published", "tweet_ids": posted_ids}


def _already_published(existing_platforms: dict | None, platform: str) -> dict | None:
    if not isinstance(existing_platforms, dict):
        return None
    prev = existing_platforms.get(platform)
    if isinstance(prev, dict) and prev.get("status") in {"published", "sent"}:
        return prev
    return None


def summarize_dispatch_status(dispatch_results: dict, asset_id: str = "") -> tuple[str, dict]:
    """
    Compute overall asset status ('Published', 'Partial', or 'Publish Failed')
    from per-platform results without masking partial failures.
    """
    attempted = [
        res for res in dispatch_results.values()
        if isinstance(res, dict) and res.get("status") != "skipped"
    ]
    succeeded = [res for res in attempted if res.get("status") in {"published", "sent"}]
    failed = [res for res in attempted if res.get("status") not in {"published", "sent"}]

    if succeeded and not failed:
        overall = "Published"
    elif succeeded and failed:
        overall = "Partial"
    else:
        overall = "Publish Failed"

    doc = {"platforms": dispatch_results}
    if asset_id:
        doc["asset_id"] = asset_id
    return overall, doc


def _x_enabled() -> bool:
    """X posting follows the Telegram switch. Off by default; a sheet read error counts as off."""
    try:
        from settings_store import get_setting

        value = get_setting("x_posting", "").strip().lower()
    except Exception as exc:  # noqa: BLE001
        print(f"[Publisher] Could not read the X switch ({exc}); leaving X paused.")
        return False
    if not value:
        return os.getenv("X_DEFAULT", "off").strip().lower() in {"on", "true", "1", "yes"}
    return value in {"on", "true", "1", "yes"}


def _safe(name: str, fn) -> dict:
    """A platform that raises must not stop the others or hide what already posted."""
    try:
        res = fn()
        return res if isinstance(res, dict) else {"status": "error", "error": f"unexpected result from {name}"}
    except Exception as exc:  # noqa: BLE001
        print(f"[Publisher] {name} raised: {exc}")
        return {"status": "error", "error": str(exc)[:300]}


def dispatch_asset_everywhere(asset_payload: dict, existing_platforms: dict | None = None, on_result=None) -> dict:
    """
    Dispatches an asset pack to any configured publishing destinations:
    - Webhook (Make/n8n/Metricool/Buffer/Upload-Post)
    - LinkedIn Posts + Documents API
    - Instagram Graph API Carousel
    - Facebook Page Graph API Post
    - X API v2 Thread

    If `existing_platforms` is provided, platforms already marked 'published' or
    'sent' are preserved and not republished. `on_result(results_so_far)` is called
    after each platform so progress can be saved straight away.
    """
    results: dict = {}

    def record(name: str, res: dict) -> None:
        results[name] = res
        if on_result:
            on_result(dict(results))

    record("webhook", _already_published(existing_platforms, "webhook") or _safe("webhook", lambda: publish_to_webhook(asset_payload)))

    prev_li = _already_published(existing_platforms, "linkedin")
    if prev_li:
        record("linkedin", prev_li)
    elif asset_payload.get("pdf_path") and Path(asset_payload["pdf_path"]).exists():
        record("linkedin", _safe("linkedin", lambda: publish_to_linkedin(
            commentary=asset_payload["linkedin_post"],
            pdf_path=asset_payload["pdf_path"],
            title=asset_payload.get("hook_title", "Thought Leadership Carousel"),
            trending_hashtags=asset_payload.get("trending_hashtags", []),
            fallback_caption=asset_payload.get("instagram_caption", ""),
            pillar=asset_payload.get("pillar", ""),
        )))
    else:
        record("linkedin", {"status": "skipped", "reason": "Local PDF file not present on runner"})

    record("instagram", _already_published(existing_platforms, "instagram") or _safe("instagram", lambda: publish_to_instagram_carousel(
        caption=asset_payload["instagram_caption"],
        slide_urls=asset_payload.get("slide_direct_urls", []),
    )))

    prev_fb = _already_published(existing_platforms, "facebook")
    if prev_fb:
        record("facebook", prev_fb)
    else:
        fb_message = (
            asset_payload.get("facebook_post")
            or asset_payload.get("instagram_caption")
            or asset_payload.get("linkedin_post", "")
        )
        record("facebook", _safe("facebook", lambda: publish_to_facebook_page(
            message=fb_message,
            slide_urls=asset_payload.get("slide_direct_urls", []),
            slide_paths=asset_payload.get("slide_paths", []),
        )))

    if _already_published(existing_platforms, "x"):
        record("x", _already_published(existing_platforms, "x"))
    elif not _x_enabled():
        record("x", {"status": "skipped", "reason": "X is paused (send /x_on in Telegram to resume)"})
    else:
        record("x", _safe("x", lambda: publish_to_x_thread(asset_payload.get("x_thread", []))))
    print("[Publisher] Dispatch summary:", json.dumps(results, default=str))
    return results
