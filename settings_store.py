"""Small key/value settings kept in a 'Settings' tab of the Google Sheet.

Lets a Telegram command change behaviour (for example Job Hunter on/off) without touching GitHub.
"""
from datetime import datetime, timezone

SETTINGS_TAB = "Settings"
HEADERS = ["Key", "Value", "Updated"]


def _tab():
    from sheets_sync import _get_or_create_tab, _open_spreadsheet

    return _get_or_create_tab(_open_spreadsheet(), SETTINGS_TAB, HEADERS)


def get_setting(key: str, default: str = "") -> str:
    ws = _tab()
    for row in ws.get_all_values()[1:]:
        if row and row[0].strip().lower() == key.lower():
            return (row[1] if len(row) > 1 else "").strip()
    return default


def set_setting(key: str, value: str) -> None:
    ws = _tab()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    for i, row in enumerate(ws.get_all_values()[1:], start=2):
        if row and row[0].strip().lower() == key.lower():
            ws.update(f"B{i}:C{i}", [[value, now]])
            return
    ws.append_row([key, value, now])
