"""Chat commands sent to the Telegram bot.

/jobs_on      turn the Job Hunter on
/jobs_off     turn the Job Hunter off (it stops using Gemini)
/jobs_status  say whether it is on
/help         list commands
"""
import re

HELP = (
    "Commands:\n"
    "/jobs_on  turn the Job Hunter on\n"
    "/jobs_off  turn it off (it stops using Gemini)\n"
    "/jobs_status  check if it is on\n"
    "/x_on  /x_off  /x_status  resume or pause posting to X\n"
    "Changes apply to the next scheduled run."
)


def parse_command(text: str) -> str:
    """'/jobs_on@MyBot please' -> 'jobs_on'. Plain 'jobs on' also works. Returns '' for anything else."""
    t = (text or "").strip().lower()
    t = re.sub(r"@\w+", "", t)
    m = re.match(r"^/?((?:jobs|x)[ _](?:on|off|status)|help)\b", t)
    return m.group(1).replace(" ", "_") if m else ""


def handle_command(text: str) -> str:
    """Run the command and return the reply to send, or '' if the text is not a command."""
    cmd = parse_command(text)
    if not cmd:
        return ""
    if cmd == "help":
        return HELP
    from job_hunter import switch

    try:
        if cmd.startswith("x_"):
            from settings_store import get_setting, set_setting

            if cmd == "x_on":
                set_setting("x_posting", "on")
                return "X posting is ON. The next publish will include X."
            if cmd == "x_off":
                set_setting("x_posting", "off")
                return "X posting is PAUSED. Other platforms are not affected."
            from social_publisher import _x_enabled

            return "X posting is " + ("ON." if _x_enabled() else "PAUSED.")
        if cmd == "jobs_on":
            switch.set_enabled(True)
            return "Job Hunter is ON. Its next scheduled run will search for jobs."
        if cmd == "jobs_off":
            switch.set_enabled(False)
            return "Job Hunter is OFF. It will not use Gemini until you send /jobs_on."
        return "Job Hunter is " + ("ON." if switch.is_enabled() else "OFF.")
    except Exception as exc:  # noqa: BLE001
        return f"I could not change that: {str(exc)[:150]}"
