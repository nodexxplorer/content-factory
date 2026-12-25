"""The Job Hunter on/off switch.

Stored in the sheet's Settings tab, changed from Telegram (/jobs_on, /jobs_off).
Off by default so it never uses the Gemini key until you turn it on.
Set JOB_HUNTER_DEFAULT=on to flip the default.
"""
import os

KEY = "job_hunter"


def default_on() -> bool:
    return os.getenv("JOB_HUNTER_DEFAULT", "off").strip().lower() in {"on", "true", "1", "yes"}


def is_enabled() -> bool:
    """True when the Job Hunter may run. Any trouble reading the setting counts as off, so a sheet error never spends quota."""
    try:
        from settings_store import get_setting

        value = get_setting(KEY, "").strip().lower()
    except Exception as exc:  # noqa: BLE001
        print(f"[Jobs] Could not read the on/off switch ({exc}). Treating it as OFF.")
        return False
    if not value:
        return default_on()
    return value in {"on", "true", "1", "yes"}


def set_enabled(on: bool) -> None:
    from settings_store import set_setting

    set_setting(KEY, "on" if on else "off")
