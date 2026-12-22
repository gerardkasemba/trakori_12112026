"""Encrypt a secret for this office PC. The database stores only the ciphertext.

The same Windows protection (DPAPI) covers the AI key and the saved passwords.
It is the machine-wide kind, so the TraKoRi service can read it. The data folder
is limited to Administrators and the account TraKoRi runs as, so other Windows
accounts cannot open the file.
"""
from __future__ import annotations

import base64
import ctypes
import os
import threading
from ctypes import wintypes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import data_dir, is_windows


class SecretError(Exception):
    pass


PREFIX = "dpapi:m1:"
_USER_PREFIX = "dpapi:v1:"
LOCAL_PREFIX = "local:v1:"
_MACHINE = 0x4
_KEY_LOCK = threading.Lock()


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def protect(text: str) -> bytes:
    raw = str(text or "").encode("utf-8")
    if not raw:
        raise SecretError("Type the key.")
    if not is_windows():
        return _seal_local(text).encode("utf-8")
    return _protect_bytes(raw, "TraKoRi AI key", _MACHINE)


def unprotect(payload: bytes) -> str:
    if not payload:
        return ""
    if not is_windows():
        text = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else str(payload)
        if text.startswith(LOCAL_PREFIX):
            return _open_local(text)
        raise SecretError("This computer could not read the saved key.")
    return _unprotect_bytes(payload).decode("utf-8")


def is_sealed(value: str) -> bool:
    text = str(value or "")
    return text.startswith((PREFIX, _USER_PREFIX, LOCAL_PREFIX))


def seal_text(text: str) -> str:
    """Encrypt one saved password. Blank text stays blank."""
    raw = str(text or "")
    if not raw or raw.startswith((PREFIX, LOCAL_PREFIX)):
        return raw
    if raw.startswith(_USER_PREFIX):
        raw = open_text(raw)
    if is_windows():
        blob = _protect_bytes(raw.encode("utf-8"), "TraKoRi", _MACHINE)
        return PREFIX + base64.b64encode(blob).decode("ascii")
    return _seal_local(raw)


def open_text(value: str) -> str:
    """Return a saved password. Text that was never encrypted is returned as it is."""
    raw = str(value or "")
    if not is_sealed(raw):
        return raw
    if raw.startswith(LOCAL_PREFIX):
        return _open_local(raw)
    if not is_windows():
        raise SecretError("Windows could not read a saved password on this sign-in.")
    prefix = PREFIX if raw.startswith(PREFIX) else _USER_PREFIX
    try:
        blob = base64.b64decode(raw[len(prefix):], validate=True)
    except ValueError as exc:
        raise SecretError("Windows could not read a saved password on this sign-in.") from exc
    return _unprotect_bytes(blob).decode("utf-8")


def reseal_key(blob: bytes) -> bytes:
    """Save an AI key so the Windows service can read it. An already-shared key is left alone."""
    if not blob or not is_windows():
        return blob
    if _machine_flag(blob):
        return blob
    return _protect_bytes(_unprotect_bytes(blob), "TraKoRi AI key", _MACHINE)


def _machine_flag(blob: bytes) -> bool:
    if len(blob) < 44:
        return False
    return bool(int.from_bytes(blob[40:44], "little") & _MACHINE)


def _protect_bytes(raw: bytes, label: str, flags: int = 0) -> bytes:
    crypt = ctypes.windll.crypt32
    kernel = ctypes.windll.kernel32
    crypt.CryptProtectData.argtypes = [
        ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    crypt.CryptProtectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    incoming = ctypes.create_string_buffer(raw)
    source = _Blob(len(raw), ctypes.cast(incoming, ctypes.POINTER(ctypes.c_byte)))
    target = _Blob()
    if not crypt.CryptProtectData(ctypes.byref(source), label, None, None, None, flags, ctypes.byref(target)):
        raise SecretError("Windows could not encrypt the key.")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel.LocalFree(target.pbData)


def _unprotect_bytes(payload: bytes) -> bytes:
    crypt = ctypes.windll.crypt32
    kernel = ctypes.windll.kernel32
    crypt.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_Blob), ctypes.POINTER(wintypes.LPWSTR), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    incoming = ctypes.create_string_buffer(payload)
    source = _Blob(len(payload), ctypes.cast(incoming, ctypes.POINTER(ctypes.c_byte)))
    target = _Blob()
    if not crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)):
        raise SecretError("Windows could not read the saved key on this sign-in.")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel.LocalFree(target.pbData)


def _local_key() -> bytes:
    """A key that stays in this PC's data folder. The database stores only ciphertext."""
    folder = data_dir() / "config"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "secret.key"
    with _KEY_LOCK:
        if not is_windows():
            try:
                os.chmod(folder, 0o700)
            except OSError:
                pass
        if not path.is_file():
            path.write_bytes(os.urandom(32))
            if not is_windows():
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
        key = path.read_bytes()
    if len(key) != 32:
        raise SecretError("The office key file is not usable.")
    return key


def _seal_local(text: str) -> str:
    nonce = os.urandom(12)
    cipher = AESGCM(_local_key()).encrypt(nonce, text.encode("utf-8"), b"trakori")
    return LOCAL_PREFIX + base64.b64encode(nonce + cipher).decode("ascii")


def _open_local(value: str) -> str:
    try:
        blob = base64.b64decode(value[len(LOCAL_PREFIX):], validate=True)
    except ValueError as exc:
        raise SecretError("This PC could not read a saved password.") from exc
    if len(blob) < 13:
        raise SecretError("This PC could not read a saved password.")
    try:
        return AESGCM(_local_key()).decrypt(blob[:12], blob[12:], b"trakori").decode("utf-8")
    except Exception as exc:
        raise SecretError("This PC could not read a saved password.") from exc


def mask(text: str) -> str:
    raw = str(text or "")
    if len(raw) < 8:
        return "saved" if raw else ""
    return f"{raw[:4]}…{raw[-4:]}"
