"""Store the laptop's Supabase connection in Windows Credential Manager."""

import ctypes
import hashlib
import json
import os
from ctypes import wintypes


TARGET = "Nobles Academic Suite/Supabase"
if os.environ.get("NOBLES_DATA_DIR", "").strip():
    import database as db
    TARGET += "/" + hashlib.sha256(str(db.DATA_DIR.resolve()).casefold().encode()).hexdigest()[:24]


class Credential(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR)]


def _api():
    if os.name != "nt":
        raise ValueError("Use protected environment settings on this operating system.")
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    return api


def read_connection():
    if os.name != "nt":
        return None
    api = _api()
    ptr = ctypes.POINTER(Credential)()
    if not api.CredReadW(TARGET, 1, 0, ctypes.byref(ptr)):
        if ctypes.get_last_error() == 1168:
            return None
        raise ValueError("Windows Credential Manager could not read the Nobles connection.")
    try:
        cred = ptr.contents
        return json.loads(ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize).decode("utf-8"))
    finally:
        api.CredFree(ptr)


def save_connection(url, secret_key):
    api = _api()
    blob = json.dumps({"mode": "local", "url": url, "secret_key": secret_key}).encode("utf-8")
    buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    cred = Credential(Type=1, TargetName=TARGET, CredentialBlobSize=len(blob), CredentialBlob=buffer,
                      Persist=2, UserName="Nobles Academic Suite")
    if not api.CredWriteW(ctypes.byref(cred), 0):
        raise ValueError("Windows Credential Manager could not save the Nobles connection.")


def replace_connection_key(secret_key):
    """Verify the replacement against the saved project before saving it."""
    import cloud_store

    saved = read_connection()
    if not saved:
        raise ValueError("No saved laptop connection was found.")
    try:
        cloud_store.configure({"mode": "local", "url": saved["url"], "secret_key": secret_key.strip()})
        cloud_store.get_document("connection-probe")
        save_connection(saved["url"], secret_key.strip())
    except (ValueError, KeyError):
        cloud_store.configure(saved)
        raise
