"""Server-side access to the dedicated Nobles Supabase project."""

import json
import hashlib
import logging
import re
import socket
import ssl
import time
from contextvars import ContextVar
from http.client import HTTPException
from pathlib import Path
from uuid import UUID
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class CloudError(ValueError):
    pass


class CloudConflict(CloudError):
    pass


class CloudUnavailable(CloudError):
    """A temporary connection failure or an unconfirmed response."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_http = build_opener(_NoRedirect())
_connection = ContextVar("nobles_cloud_connection", default=("", "", "", ""))


def deployment_school_id(url):
    identity_file = Path(__file__).with_name("school_identity.json")
    if not identity_file.exists():
        return ""
    try:
        identity = json.loads(identity_file.read_text(encoding="utf-8"))
        return str(UUID(identity["school_id"])) if identity.get("project_url") == url else ""
    except (ValueError, KeyError, OSError):
        raise CloudError("The school identity file is invalid.") from None


def configure(config):
    _connection.set(("", "", "", ""))
    if not config or not config.get("mode"):
        return
    mode = str(config.get("mode", "")).strip()
    url = str(config.get("url", "")).rstrip("/")
    key = str(config.get("secret_key", "")).strip()
    if mode not in {"local", "online"} or not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", url) or not key.startswith("sb_secret_"):
        raise CloudError("The Nobles sync configuration needs a valid Supabase project URL, secret key and mode.")
    school_id = str(config.get("school_id", "")).strip()
    if mode == "online" and not school_id:
        school_id = deployment_school_id(url)
    _connection.set((mode, url, key, school_id))


def mode():
    return _connection.get()[0]


def configuration():
    """Return the current server-side connection for the laptop receiver."""
    mode, url, key, school_id = _connection.get()
    return {"mode": mode, "url": url, "secret_key": key, "school_id": school_id}


def project_url():
    return _connection.get()[1]


def school_pin():
    return _connection.get()[3]


def _request(path, body=None):
    current_mode, url, key, _ = _connection.get()
    if not current_mode:
        raise CloudError("Nobles cloud sync is not configured.")
    data = json.dumps(body, allow_nan=False).encode("utf-8") if body is not None else None
    headers = {"apikey": key, "Accept": "application/json", "Content-Type": "application/json"}
    req = Request(url + "/rest/v1/" + path, data=data, headers=headers, method="POST" if data is not None else "GET")
    # Only repeat reads. A write may have reached the server even if its reply was lost.
    read_only = data is None or path == "rpc/nobles_sync_protocol"
    attempts = 3 if read_only else 1
    for attempt in range(attempts):
        try:
            with _http.open(req, timeout=12 if read_only else 20) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as err:
            status = err.code
            err.close()
            if status in (401, 403):
                raise CloudError("Supabase rejected the school connection. Check the saved server key and project.") from None
            if status not in (408, 429, 500, 502, 503, 504):
                raise CloudError(f"Supabase rejected the request (HTTP {status}). Check the school setup.") from None
            failure = "Supabase is temporarily busy. Try again shortly."
        except (URLError, OSError, HTTPException, ValueError) as err:
            reason = getattr(err, "reason", err)
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise CloudError("The secure connection could not be verified. Check the laptop date and network.") from None
            if isinstance(reason, socket.gaierror):
                failure = "The school connection could not find Supabase. Check the internet and DNS connection."
            else:
                failure = "The school connection was interrupted. Check the internet connection and retry."
        if attempt + 1 < attempts:
            time.sleep((0.5, 1.2)[attempt])
    logging.warning("Supabase %s request unavailable after %s attempt(s)", "read" if read_only else "write", attempts)
    raise CloudUnavailable(failure) from None


def get_document(key):
    query = urlencode({"select": "key,payload,revision", "key": "eq." + key})
    rows = _request("nobles_sync_documents?" + query)
    return rows[0] if rows else None


def get_revision(key):
    query = urlencode({"select": "revision", "key": "eq." + key})
    rows = _request("nobles_sync_documents?" + query)
    return rows[0]["revision"] if rows else 0


def list_documents(prefix, kind=None):
    result, offset = [], 0
    while True:
        filters = {"select": "key,payload,revision", "key": "like." + prefix + "*", "order": "key", "limit": 500, "offset": offset}
        if kind:
            filters["payload->>kind"] = "eq." + kind
        query = urlencode(filters)
        rows = _request("nobles_sync_documents?" + query)
        result.extend(rows)
        if len(rows) < 500:
            return result
        offset += len(rows)


def put_document(key, payload, expected):
    try:
        revision = _request("rpc/nobles_put_document", {"p_key": key, "p_payload": payload, "p_expected": expected})
    except CloudUnavailable:
        # Recover a lost acknowledgement without repeating a potentially committed write.
        try:
            current = get_document(key)
        except CloudError:
            current = None
        if current and current["revision"] == expected + 1 and current["payload"] == payload:
            return current["revision"]
        raise CloudUnavailable("The save could not be confirmed. Reload the latest entry before trying again.") from None
    if revision is None:
        raise CloudConflict("This record changed elsewhere. Reload the latest version before saving.")
    return int(revision)


def protocol_version():
    return int(_request("rpc/nobles_sync_protocol", {}))


def login_guard(username, *, success=False):
    account_hash = hashlib.sha256(username.strip().casefold().encode("utf-8")).hexdigest()
    return int(_request("rpc/nobles_login_guard", {"p_account_hash": account_hash, "p_success": success}))


def expire_drafts():
    return int(_request("rpc/nobles_expire_drafts", {}))


def test_connection():
    """Verify a private write, read and revision update without student data."""
    key = "connection-test"
    existing = get_document(key)
    revision = put_document(key, {"kind": "connection_test", "state": "written"},
                            existing["revision"] if existing else 0)
    document = get_document(key)
    if not document or document["revision"] != revision or document["payload"].get("state") != "written":
        raise CloudError("Supabase did not return the test record as expected.")
    put_document(key, {"kind": "connection_test", "state": "complete"}, revision)
