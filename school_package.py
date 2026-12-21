"""Build a clean, data-free installation for a new school."""

import io
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent
# Only application source and public setup instructions may enter the package.
FILES = (
    "app.py", "assessment_rules.py", "auth.py", "backup_service.py", "cloud_bridge.py",
    "cloud_store.py", "database.py", "governance.py", "local_vault.py", "principal_comments.py",
    "production_ui.py", "published_catalog.py", "report_readiness.py", "reporting.py",
    "school_branding.py", "school_package.py", "school_queries.py", "score_cleanup.py",
    "score_transfer.py", "session_transition.py", "session_transition_ui.py", "new_school_ui.py",
    "subject_requests.py", "sync_worker.py", "requirements.txt", "supabase_setup.sql",
    "supabase_production_upgrade.sql", "supabase_period_publication.sql",
)
TEMPLATES = {
    "school_templates/start_school.bat": "start_school.bat",
    "school_templates/launch_school.py": "launch_school.py",
    "NEW_SCHOOL_SETUP.md": "NEW_SCHOOL_SETUP.md",
}


def build_package(name, address="", phone="", email=""):
    details = {"school_name": name.strip(), "school_address": address.strip(),
               "school_phone": phone.strip(), "school_email": email.strip()}
    if not 2 <= len(details["school_name"]) <= 100:
        raise ValueError("Enter a school name between 2 and 100 characters.")
    if any(len(value) > 250 or any(ord(c) < 32 for c in value) for value in details.values()):
        raise ValueError("Keep school details on one line, within 250 characters.")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename in FILES:
            archive.write(ROOT / filename, filename)
        for filename, destination in TEMPLATES.items():
            source = ROOT / filename
            if not source.exists():
                source = ROOT / destination
            archive.write(source, destination)
        archive.writestr("school_setup.json", json.dumps(details, ensure_ascii=False, indent=2) + "\n")
        archive.writestr(".gitignore", ".venv/\nschool_data/\ndata/\n__pycache__/\n*.pyc\n*.sqlite*\n*.db\n"
                         "backups/\n.streamlit/secrets.toml\n.env\n")
    return output.getvalue()


def package_name(name):
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "school"
    return f"{slug}-academic-suite.zip"
