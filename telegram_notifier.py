import os
from pathlib import Path
import requests
from schemas import ContentAssetPack


def send_drafts_ready(pack: ContentAssetPack, seed: dict, paths: dict, drive_info: dict | None = None) -> bool:
    """Ping Telegram that a new set of drafts is ready to review, and attach the carousel PDF."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[Telegram] Skipped notification (TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set).")
        return False

    drive_line = ""
    if drive_info and drive_info.get("folder_url"):
        drive_line = f"☁️ <b>Slides and PDF:</b> {drive_info['folder_url']}\n"

    message = (
        f"✅ <b>New drafts ready ({seed.get('target_week', '')})</b>\n"
        f"<b>Pillar:</b> {seed.get('pillar', '')}\n"
        f"<b>Hook:</b> {pack.hook_title}\n\n"
        f"{drive_line}"
        f"Open the Staging_Review_Hub tab in your sheet, check the posts, and set "
        f"Approval_Status to Approved when you're happy."
    )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": message[:4000], "parse_mode": "HTML"},
        timeout=15,
    )

    pdf_path = Path(paths.get("pdf_path", ""))
    if pdf_path.exists():
        doc_url = f"https://api.telegram.org/bot{token}/sendDocument"
        with pdf_path.open("rb") as f:
            requests.post(
                doc_url,
                data={"chat_id": chat_id, "caption": f"📄 LinkedIn Carousel PDF — {seed.get('seed_id', '')}"},
                files={"document": (pdf_path.name, f, "application/pdf")},
                timeout=30,
            )

    if resp.ok:
        print(f"[Telegram] Drafts-ready notice + PDF sent for {seed.get('seed_id')}.")
        return True
    print(f"[Telegram] Failed: {resp.status_code} {resp.text}")
    return False
