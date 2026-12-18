import os
import requests
from requests_oauthlib import OAuth1


def check_auth_health() -> dict[str, dict]:
    """Run read-only checks against all configured social, AI, storage, and notification integrations."""
    results: dict[str, dict] = {}

    # 1. Facebook Page
    fb_token = os.getenv("FACEBOOK_ACCESS_TOKEN", "").strip()
    fb_page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    fb_ver = os.getenv("FACEBOOK_GRAPH_VERSION", "").strip() or "v26.0"
    if not fb_token or not fb_page_id:
        results["facebook"] = {"status": "skipped", "detail": "FACEBOOK_ACCESS_TOKEN or FACEBOOK_PAGE_ID not set"}
    else:
        try:
            r = requests.get(
                f"https://graph.facebook.com/{fb_ver}/{fb_page_id}",
                params={"fields": "id,name", "access_token": fb_token},
                timeout=15,
            )
            if r.ok:
                data = r.json()
                results["facebook"] = {"status": "ok", "detail": f"{data.get('name', '')} ({data.get('id', '')})"}
            else:
                results["facebook"] = {"status": "error", "detail": f"{r.status_code}: {r.text[:200]}"}
        except Exception as exc:
            results["facebook"] = {"status": "error", "detail": str(exc).split("?", 1)[0][:200]}

    # 2. Instagram
    ig_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    ig_ver = os.getenv("INSTAGRAM_GRAPH_VERSION", "").strip() or "v26.0"
    if not ig_token or not ig_user_id:
        results["instagram"] = {"status": "skipped", "detail": "INSTAGRAM_ACCESS_TOKEN or INSTAGRAM_USER_ID not set"}
    else:
        try:
            r = requests.get(
                f"https://graph.facebook.com/{ig_ver}/{ig_user_id}",
                params={"fields": "id,username", "access_token": ig_token},
                timeout=15,
            )
            if r.ok:
                data = r.json()
                results["instagram"] = {"status": "ok", "detail": f"@{data.get('username', '')} ({data.get('id', '')})"}
            else:
                results["instagram"] = {"status": "error", "detail": f"{r.status_code}: {r.text[:200]}"}
        except Exception as exc:
            results["instagram"] = {"status": "error", "detail": str(exc).split("?", 1)[0][:200]}

    # 3. LinkedIn
    li_token = os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip()
    li_urn = os.getenv("LINKEDIN_PERSON_URN", "").strip()
    if not li_token or not li_urn:
        results["linkedin"] = {"status": "skipped", "detail": "LINKEDIN_ACCESS_TOKEN or LINKEDIN_PERSON_URN not set"}
    else:
        try:
            r = requests.get(
                "https://api.linkedin.com/v2/userinfo",
                headers={"Authorization": f"Bearer {li_token}"},
                timeout=15,
            )
            if r.ok:
                results["linkedin"] = {"status": "ok", "detail": r.json().get("name", li_urn)}
            elif r.status_code == 403:
                results["linkedin"] = {"status": "ok", "detail": f"Token active (limited read scope) for {li_urn}"}
            else:
                results["linkedin"] = {"status": "error", "detail": f"{r.status_code}: {r.text[:200]}"}
        except Exception as exc:
            results["linkedin"] = {"status": "error", "detail": str(exc)[:200]}

    # 4. X / Twitter
    x_creds = [
        os.getenv("X_API_KEY", "").strip(),
        os.getenv("X_API_SECRET", "").strip(),
        os.getenv("X_ACCESS_TOKEN", "").strip(),
        os.getenv("X_ACCESS_TOKEN_SECRET", "").strip(),
    ]
    if not all(x_creds):
        results["x"] = {"status": "skipped", "detail": "X_API_* credentials not set"}
    else:
        try:
            r = requests.get("https://api.twitter.com/2/users/me", auth=OAuth1(*x_creds), timeout=15)
            if r.ok:
                user = r.json().get("data", {})
                results["x"] = {"status": "ok", "detail": f"@{user.get('username', '')}"}
            else:
                results["x"] = {"status": "error", "detail": f"{r.status_code}: {r.text[:200]}"}
        except Exception as exc:
            results["x"] = {"status": "error", "detail": str(exc)[:200]}

    # 5. Telegram
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not tg_token or not tg_chat:
        results["telegram"] = {"status": "skipped", "detail": "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set"}
    else:
        try:
            r = requests.get(f"https://api.telegram.org/bot{tg_token}/getMe", timeout=15)
            if r.ok and r.json().get("ok"):
                bot_user = r.json().get("result", {}).get("username", "bot")
                results["telegram"] = {"status": "ok", "detail": f"@{bot_user} -> chat {tg_chat}"}
            else:
                results["telegram"] = {"status": "error", "detail": f"{r.status_code}: {r.text[:200]}"}
        except Exception as exc:
            results["telegram"] = {"status": "error", "detail": str(exc)[:200]}

    # 6. Google Sheets
    if not os.getenv("GOOGLE_SHEET_ID", "").strip():
        results["google_sheets"] = {"status": "skipped", "detail": "GOOGLE_SHEET_ID not set"}
    else:
        try:
            from sheets_sync import _open_spreadsheet

            sh = _open_spreadsheet()
            results["google_sheets"] = {"status": "ok", "detail": sh.title}
        except Exception as exc:
            results["google_sheets"] = {"status": "error", "detail": str(exc)[:200]}

    # 7. Gemini API
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        results["gemini"] = {"status": "skipped", "detail": "GEMINI_API_KEY not set"}
    else:
        try:
            from google import genai

            client = genai.Client(api_key=gemini_key)
            models = list(client.models.list())
            results["gemini"] = {"status": "ok", "detail": f"{len(models)} model(s) accessible"}
        except Exception as exc:
            results["gemini"] = {"status": "error", "detail": str(exc)[:200]}

    # 8. Google Drive
    drive_folder_id = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    if not drive_folder_id:
        results["google_drive"] = {"status": "skipped", "detail": "GOOGLE_DRIVE_FOLDER_ID not set"}
    else:
        try:
            from cloud_storage import _get_drive_service

            service, _ = _get_drive_service()
            if service is None:
                results["google_drive"] = {"status": "error", "detail": "Drive credentials not configured"}
            else:
                meta = service.files().get(fileId=drive_folder_id, fields="id,name", supportsAllDrives=True).execute()
                results["google_drive"] = {"status": "ok", "detail": f"{meta.get('name', '')} ({meta.get('id', '')})"}
        except Exception as exc:
            results["google_drive"] = {"status": "error", "detail": str(exc)[:200]}

    # 9. ImgBB
    imgbb_key = os.getenv("IMGBB_API_KEY", "").strip()
    if not imgbb_key:
        results["imgbb"] = {"status": "skipped", "detail": "IMGBB_API_KEY not set"}
    else:
        try:
            r = requests.post("https://api.imgbb.com/1/upload", params={"key": imgbb_key}, timeout=15)
            body = r.text[:200]
            if r.status_code == 400 and "invalid" not in body.lower():
                results["imgbb"] = {"status": "ok", "detail": "API key accepted"}
            elif r.ok:
                results["imgbb"] = {"status": "ok", "detail": "Reachable"}
            else:
                results["imgbb"] = {"status": "error", "detail": f"{r.status_code}: {body}"}
        except Exception as exc:
            results["imgbb"] = {"status": "error", "detail": str(exc).split("?", 1)[0][:200]}

    # 10. Publishing Webhook
    webhook_url = os.getenv("PUBLISH_WEBHOOK_URL", "").strip()
    if not webhook_url:
        results["webhook"] = {"status": "skipped", "detail": "PUBLISH_WEBHOOK_URL not set"}
    else:
        try:
            r = requests.head(webhook_url, timeout=10, allow_redirects=True)
            if r.status_code < 500:
                results["webhook"] = {"status": "ok", "detail": f"Reachable (HTTP {r.status_code})"}
            else:
                results["webhook"] = {"status": "error", "detail": f"HTTP {r.status_code}"}
        except Exception as exc:
            results["webhook"] = {"status": "error", "detail": str(exc).split("?", 1)[0][:200]}

    return results
