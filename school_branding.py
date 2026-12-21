"""Public branding for a separately packaged school installation."""

import json
from pathlib import Path


def setup_details():
    path = Path(__file__).with_name("school_setup.json")
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not str(data.get("school_name", "")).strip():
            raise ValueError
        return {key: str(data.get(key, "")).strip() for key in
                ("school_name", "school_address", "school_phone", "school_email")}
    except (ValueError, OSError):
        raise ValueError("The school setup file is invalid. Check the installation package.") from None


def app_title():
    details = setup_details()
    return f'{details["school_name"]} Academic Suite' if details else "Nobles Academic Suite"


def admission_prefix(school_name):
    letters = "".join(word[0] for word in str(school_name).split() if word[0].isalpha()).upper()
    return letters[:4] or "STU"
