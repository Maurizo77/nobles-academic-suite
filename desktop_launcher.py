"""Start the laptop app from its Windows desktop shortcut."""

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser


ROOT = Path(__file__).resolve().parent
PID_FILE = ROOT / "data" / "local_app.pid"
STATE_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NoblesAcademicSuite"
STATE_FILE = STATE_DIR / "desktop_state.json"
LOG_FILE = STATE_DIR / "launcher.log"

KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
KERNEL.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
KERNEL.OpenProcess.restype = wintypes.HANDLE
KERNEL.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
KERNEL.WaitForSingleObject.restype = wintypes.DWORD
KERNEL.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
KERNEL.CloseHandle.argtypes = (wintypes.HANDLE,)


def process_started(pid):
    handle = KERNEL.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        return None
    try:
        if KERNEL.WaitForSingleObject(handle, 0) != 258:
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if KERNEL.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        KERNEL.CloseHandle(handle)
    return None


def source_fingerprint():
    digest = hashlib.sha256()
    for path in sorted(ROOT.glob("*.py")):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def healthy(port):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as response:
            return response.status == 200 and response.read().strip() == b"ok"
    except (OSError, ValueError):
        return False


def read_owned_state():
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        pid, started, port = int(state["pid"]), int(state["started"]), int(state["port"])
        if pid > 0 and 1 <= port <= 65535 and process_started(pid) == started:
            return state
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def stop_owned_server(state):
    # A matching creation time protects unrelated processes if Windows reused a PID.
    pid = int(state["pid"])
    if process_started(pid) != int(state["started"]):
        return
    result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    deadline = time.monotonic() + 10
    while process_started(pid) == int(state["started"]) and time.monotonic() < deadline:
        time.sleep(0.2)
    if process_started(pid) == int(state["started"]):
        raise RuntimeError("The previous Nobles server could not be stopped. Close its window and try again.")


def available_port():
    import socket
    for port in range(8519, 8719):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No local port is available. Close an unused app and try again.")


def open_browser(port):
    url = f"http://127.0.0.1:{port}/"
    if not webbrowser.open(url):
        raise RuntimeError(f"Open this address in your browser: {url}")


def check_imports(python):
    command = [str(python), "-c", "from assessment_rules import AFFECTIVE_TRAITS, PSYCHOMOTOR_TRAITS, moderate_class_scores; import cloud_bridge, cloud_store, auth, reporting"]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                            creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    if result.returncode:
        with LOG_FILE.open("a", encoding="utf-8") as log:
            log.write("\nStartup import check failed.\n" + result.stderr)
        raise RuntimeError(f"The app's Python files could not be loaded. See {LOG_FILE}")


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    mutex = KERNEL.CreateMutexW(None, False, "Local\\NoblesAcademicSuiteDesktopLauncher")
    if not mutex:
        raise RuntimeError("Could not start the desktop launcher.")
    acquired = False
    try:
        acquired = KERNEL.WaitForSingleObject(mutex, 75000) in (0, 128)
        if not acquired:
            raise RuntimeError("The app is already starting. Please try again shortly.")
        fingerprint = source_fingerprint()
        state = read_owned_state()
        if state and state.get("fingerprint") == fingerprint and healthy(int(state["port"])):
            open_browser(int(state["port"]))
            return
        python = Path(sys.executable).with_name("python.exe")
        check_imports(python)
        if state:
            stop_owned_server(state)
        port = available_port()
        env = os.environ.copy()
        env["NOBLES_LOCAL_SETUP"] = "1"
        command = [str(python), "-m", "streamlit", "run", str(ROOT / "app.py"),
                   "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless", "true"]
        with LOG_FILE.open("a", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and process.poll() is None:
            if healthy(port):
                started = process_started(process.pid)
                if started is None:
                    break
                PID_FILE.parent.mkdir(parents=True, exist_ok=True)
                PID_FILE.write_text(str(process.pid), encoding="ascii")
                STATE_FILE.write_text(json.dumps({"pid": process.pid, "port": port, "started": started,
                                                  "fingerprint": fingerprint}), encoding="utf-8")
                open_browser(port)
                return
            time.sleep(0.4)
        if process.poll() is None:
            process.terminate()
        raise RuntimeError(f"The app could not start. See {LOG_FILE}")
    finally:
        if acquired:
            KERNEL.ReleaseMutex(mutex)
        KERNEL.CloseHandle(mutex)


# Explicit handle types avoid truncation on 64-bit Windows.
KERNEL.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
KERNEL.CreateMutexW.restype = wintypes.HANDLE
KERNEL.ReleaseMutex.argtypes = (wintypes.HANDLE,)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(None, str(error), "Nobles Academic Suite", 0x10)
