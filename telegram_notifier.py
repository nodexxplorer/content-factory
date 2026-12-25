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

    seed_id = str(seed.get("seed_id", "")).strip()
    payload = {"chat_id": chat_id, "text": message[:4000], "parse_mode": "HTML"}
    if seed_id:
        payload["reply_markup"] = {
            "inline_keyboard": [
                [
                    {"text": "✅ Approve", "callback_data": f"approve:{seed_id}"},
                    {"text": "⏭️ Skip", "callback_data": f"skip:{seed_id}"},
                ]
            ]
        }

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(url, json=payload, timeout=15)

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


def process_telegram_approvals() -> dict[str, list[str]]:
    """Poll pending Telegram inline button callbacks and update Staging_Review_Hub."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    summary: dict[str, list[str]] = {"approved": [], "skipped": []}
    if not token or not chat_id:
        return summary

    base = f"https://api.telegram.org/bot{token}"
    try:
        resp = requests.get(
            f"{base}/getUpdates",
            params={"allowed_updates": '["callback_query","message"]', "timeout": 0},
            timeout=15,
        )
        if not resp.ok:
            return summary
        updates = resp.json().get("result", [])
    except Exception as exc:
        print(f"[Telegram] Failed polling approvals: {exc}")
        return summary

    if not updates:
        return summary

    from sheets_sync import update_staging_status_by_seed

    max_update_id = 0
    for upd in updates:
        max_update_id = max(max_update_id, int(upd.get("update_id", 0)))
        msg = upd.get("message") or {}
        if msg and str((msg.get("chat") or {}).get("id", "")).strip() == chat_id:
            from telegram_commands import handle_command

            reply = handle_command(str(msg.get("text", "")))
            if reply:
                summary.setdefault("commands", []).append(str(msg.get("text", ""))[:40])
                try:
                    requests.post(f"{base}/sendMessage", json={"chat_id": chat_id, "text": reply}, timeout=15)
                except Exception as exc:  # noqa: BLE001
                    print(f"[Telegram] Could not reply to command: {exc}")
            continue
        cq = upd.get("callback_query") or {}
        cq_id = cq.get("id", "")
        msg_chat_id = str((cq.get("message") or {}).get("chat", {}).get("id", "")).strip()
        data = str(cq.get("data", "")).strip()

        if msg_chat_id != chat_id or ":" not in data:
            continue

        action, seed_id = data.split(":", 1)
        if action not in {"approve", "skip"} or not seed_id:
            continue

        new_status = "Approved" if action == "approve" else "Skipped"
        updated = update_staging_status_by_seed(seed_id, new_status=new_status)
        if updated:
            summary["approved" if action == "approve" else "skipped"].append(seed_id)
            ack = f"{'✅ Approved' if action == 'approve' else '⏭️ Skipped'} {seed_id}"
        else:
            ack = f"No pending draft found for {seed_id}"

        if cq_id:
            requests.post(
                f"{base}/answerCallbackQuery",
                json={"callback_query_id": cq_id, "text": ack},
                timeout=10,
            )

    if max_update_id:
        requests.get(f"{base}/getUpdates", params={"offset": max_update_id + 1, "timeout": 0}, timeout=10)

    return summary
