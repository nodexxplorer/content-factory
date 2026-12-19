"""Search targets, scoring weights and limits. Edit here, not in the logic."""
import os

# How many leads one run may write to the sheet.
MAX_NEW_LEADS_PER_RUN = int(os.getenv("JOB_MAX_NEW_LEADS", "").strip() or 5)
# Leads under this score are dropped. 80+ is a strong match, 60-79 a potential one.
MIN_SCORE = int(os.getenv("JOB_MIN_SCORE", "").strip() or 60)
STRONG_SCORE = 80

JOB_LEADS_TAB = "Job_Leads"
JOB_RUNS_TAB = "Job_Runs"
SENT_LOG_TAB = "Sent_Log"

# Outreach safety limits.
MAX_EMAILS_PER_DAY = int(os.getenv("JOB_MAX_EMAILS_PER_DAY", "").strip() or 5)
SAME_RECIPIENT_COOLDOWN_DAYS = 30

# Role families. A title that hits any keyword belongs to that family.
TECH_TITLE_PATTERN = (
    r"engineer|developer|programmer|designer|architect|scientist|analyst|intern|software|\bdev\b|devops|"
    r"front.?end|back.?end|full.?stack|react|web3|blockchain|llm|machine learning|\bai\b|\bml\b"
)

ROLE_FAMILIES: dict[str, list[str]] = {
    "Frontend / Web": [
        "frontend", "front-end", "front end", "web developer", "web designer", "react",
        "next.js", "nextjs", "javascript", "typescript", "ui developer", "ui engineer",
        "full-stack", "full stack", "fullstack", "web engineer",
    ],
    "AI / ML": [
        "machine learning", "ml engineer", "ai engineer", "artificial intelligence",
        "data scientist", "data analyst", "nlp", "llm", "prompt engineer", "ai developer",
    ],
    "Web3": ["web3", "blockchain", "solidity", "smart contract", "dapp", "crypto"],
    "Software / Backend": [
        "software engineer", "software developer", "backend", "back-end", "python developer",
        "python engineer", "fastapi", "api developer",
    ],
    "Community / Content": [
        "developer advocate", "developer relations", "devrel", "community manager",
        "community lead", "technical writer", "technical content", "content engineer",
    ],
}

# Titles containing these are too senior for a junior profile.
SENIOR_TITLE_PATTERN = (
    r"\b(senior|sr\.?|lead|principal|staff|head of|director|vp|vice president|architect|"
    r"manager of engineering|engineering manager)\b"
)
# Entry-level signals.
JUNIOR_PATTERN = r"\b(junior|jr\.?|entry[- ]level|intern(ship)?|graduate|trainee|apprentice|associate)\b"
# Location phrases that rule a remote job out for someone in Nigeria.
LOCATION_BLOCK_PATTERN = (
    r"(us|u\.s\.|usa|united states|canada|uk|u\.k\.|united kingdom|eu|europe|germany|australia)"
    r"[\s-]*(only|residents|based|citizens)|"
    r"(must|need to|should)\s+(be\s+)?(located|based|reside|authorized|authorised|eligible)\s+(in|to work in)\s+"
    r"(the\s+)?(us|u\.s\.|usa|united states|canada|uk|united kingdom|eu|europe)"
)
LOCATION_OK_WORDS = ["worldwide", "anywhere", "global", "africa", "nigeria", "emea", "lagos", "abuja", "uyo"]

# Scoring weights (sum to 100).
WEIGHTS = {"skills": 30, "role": 25, "experience": 20, "location": 15, "recency": 10}

USER_AGENT = "nodexxplorer-job-hunter/0.1 (+https://github.com/nodexxplorer/content-factory)"
HTTP_TIMEOUT = 20
