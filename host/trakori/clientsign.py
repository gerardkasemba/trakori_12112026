"""Sign the scripts and driver files TraKoRi-Connect downloads.

The private key stays in this PC's data folder. Employee PCs keep only the public
half, and they refuse a file that was not signed with it.
"""
from __future__ import annotations

import base64
import hashlib
import threading
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .config import data_dir, is_windows
from .secretsbox import open_text, seal_text

_LOCK = threading.Lock()
_CACHE: dict | None = None
_CACHE_DIR = ""


class SignError(Exception):
    pass


def _folder() -> Path:
    folder = data_dir() / "config"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _private_path() -> Path:
    return _folder() / "client-sign.key"


def _b64_int(value: int) -> str:
    length = max(1, (value.bit_length() + 7) // 8)
    return base64.b64encode(value.to_bytes(length, "big")).decode("ascii")


def public_xml(private_key) -> str:
    numbers = private_key.public_key().public_numbers()
    modulus = _b64_int(numbers.n)
    exponent = _b64_int(numbers.e)
    return f"<RSAKeyValue><Modulus>{modulus}</Modulus><Exponent>{exponent}</Exponent></RSAKeyValue>"


def short_code(xml: str | None = None) -> str:
    """The code the office PC and the first employee PC both show."""
    text = public_material() if xml is None else xml
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16].upper()
    return "-".join(digest[i:i + 4] for i in range(0, 16, 4))


def _lock_private_key(path: Path) -> None:
    """Only the Windows service and administrators can read the private key."""
    if not is_windows():
        return
    from .hidden import run as hidden_run
    hidden_run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", "*S-1-5-18:F", "*S-1-5-32-544:F"],
        capture_output=True, text=True, timeout=20,
    )


def _load() -> dict:
    global _CACHE, _CACHE_DIR
    folder = str(_folder())
    with _LOCK:
        if _CACHE is not None and _CACHE_DIR == folder:
            return _CACHE
        path = _private_path()
        if path.is_file():
            pem = open_text(path.read_text(encoding="utf-8").strip())
            private_key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
        else:
            private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            pem = private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode("ascii")
            path.write_text(seal_text(pem), encoding="utf-8")
            _lock_private_key(path)
        xml = public_xml(private_key)
        _CACHE = {"key": private_key, "xml": xml, "code": short_code(xml)}
        _CACHE_DIR = folder
        return _CACHE


def public_material() -> str:
    return _load()["xml"]


def public_pem() -> str:
    """The office public key in the form a Mac can check with openssl."""
    key = _load()["key"].public_key()
    return key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def sign(body: bytes) -> str:
    signature = _load()["key"].sign(body, padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(signature).decode("ascii")


def verify(body: bytes, signature: str) -> None:
    try:
        raw = base64.b64decode(signature, validate=True)
        _load()["key"].public_key().verify(raw, body, padding.PKCS1v15(), hashes.SHA256())
    except Exception as exc:
        raise SignError("TraKoRi refused this file. It was not signed by the office PC.") from exc
