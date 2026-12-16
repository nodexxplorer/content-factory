import os
import requests
from requests_oauthlib import OAuth1


def check_auth_health() -> dict[str, dict]:
    """Run read-only checks against configured social, sheet, and notification integrations."""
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
            results["facebook"] = {"status": "error", "detail": str(exc)[:200]}

    # 2. LinkedIn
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

    # 3. X / Twitter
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

    # 4. Telegram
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

    # 5. Google Sheets
    if not os.getenv("GOOGLE_SHEET_ID", "").strip():
        results["google_sheets"] = {"status": "skipped", "detail": "GOOGLE_SHEET_ID not set"}
    else:
        try:
            from sheets_sync import _open_spreadsheet

            sh = _open_spreadsheet()
            results["google_sheets"] = {"status": "ok", "detail": sh.title}
        except Exception as exc:
            results["google_sheets"] = {"status": "error", "detail": str(exc)[:200]}

    return results
