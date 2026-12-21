"""Receive teacher submissions while the laptop's app process is running."""

import logging
import threading
from datetime import datetime, timezone

import cloud_bridge
import cloud_store


_lock = threading.Lock()
_wake = threading.Event()
_thread = None
_config = None
_status = {"last_check": None, "received": 0, "review_count": 0, "error": ""}


def _receive():
    while True:
        with _lock:
            config = dict(_config)
        try:
            cloud_store.configure(config)
            count, errors = cloud_bridge.sync_downloads(force=True)
            error = ""
        except ValueError as err:
            count, errors, error = 0, [], str(err)
        except Exception:
            logging.exception("The Nobles laptop receiver could not complete a sync.")
            count, errors, error = 0, [], "The receiver needs attention. Check Cloud Sync and the laptop log."
        with _lock:
            _status["last_check"] = datetime.now(timezone.utc).isoformat()
            _status["received"] += count
            _status["review_count"] = len(errors)
            _status["error"] = error
        _wake.wait(30)
        _wake.clear()


def start(config):
    """Start one receiver per laptop app process and refresh its connection safely."""
    global _thread, _config
    if config.get("mode") != "local":
        return
    with _lock:
        if _config != config:
            _config = dict(config)
            _wake.set()
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_receive, name="NoblesCloudReceiver", daemon=True)
            _thread.start()


def status():
    with _lock:
        return dict(_status)
