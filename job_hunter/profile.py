import tomllib
from pathlib import Path

PROFILE_PATH = Path(__file__).with_name("profile.toml")


def load_profile(path: Path = PROFILE_PATH) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def profile_skills(profile: dict) -> list[str]:
    skills = profile.get("skills", {})
    return [s for s in skills.get("core", []) + skills.get("also", [])]
