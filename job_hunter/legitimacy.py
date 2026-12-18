"""Cheap scam checks. 'reject' flags drop the lead; 'note' flags are shown in the sheet."""
import re

REJECT = {
    r"(registration|training|application|processing|admin|onboarding)\s+fee": "asks for a fee",
    r"\bpay\s+(a|the|us)\b.{0,30}\b(fee|deposit)\b": "asks for payment",
    r"(send|transfer)\s+(us\s+)?(money|funds|payment)": "asks for money",
    r"guaranteed\s+(income|salary|earnings)": "promises guaranteed income",
    r"no\s+experience.{0,40}earn\s+\$?\d": "too-good-to-be-true pay claim",
}
NOTE = {
    r"whatsapp\s+(only|us\s+to\s+apply)|apply\s+(only\s+)?(via|on|through)\s+whatsapp": "applications only via WhatsApp",
    r"telegram\s+(only|to\s+apply)": "applications only via Telegram",
    r"@(gmail|yahoo|outlook|hotmail)\.com": "recruiter uses a free email address",
}


def check(text: str) -> tuple[list[str], list[str]]:
    """Return (reject_reasons, notes)."""
    low = (text or "").lower()
    rejects = [why for pat, why in REJECT.items() if re.search(pat, low)]
    notes = [why for pat, why in NOTE.items() if re.search(pat, low)]
    return rejects, notes
