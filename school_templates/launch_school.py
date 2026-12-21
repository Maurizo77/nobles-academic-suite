"""Start a new school's isolated local installation on Windows."""

import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main():
    if sys.version_info < (3, 11):
        print("Python 3.11 or newer is required.")
        return 1
    requirements = ROOT / "requirements.txt"
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
    marker = Path(sys.prefix) / ".requirements.sha256"
    if not marker.exists() or marker.read_text(encoding="utf-8") != digest:
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(requirements)], check=True)
        marker.write_text(digest, encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("NOBLES_SYNC_", "NOBLES_INITIAL_ADMIN_")) or key == "NOBLES_SCHOOL_ID":
            del env[key]
    env["NOBLES_DATA_DIR"] = str(ROOT / "school_data")
    env["NOBLES_LOCAL_SETUP"] = "1"
    env["NOBLES_IGNORE_HOST_SECRETS"] = "1"
    print(f"Opening the school app at http://127.0.0.1:{port}/", flush=True)
    print("Keep this window open while using the app.", flush=True)
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
                            "--server.address", "127.0.0.1", "--server.port", str(port),
                            "--server.headless", "false"], cwd=ROOT, env=env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Could not start the school app. {error}")
        sys.exit(1)
