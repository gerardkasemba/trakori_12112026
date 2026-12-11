"""See whether a copier web page opens, without printing the page or the password.

Example:
  .venv\\Scripts\\python.exe tools\\copier_check.py 10.2.10.94 hp --user admin --ask-password
"""
from __future__ import annotations

import argparse
import getpass
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trakori.copierbook import (  # noqa: E402
    _BOOKS,
    _SMTP_PAGES,
    _no_answer,
    _opener,
    _request,
    _signed_opener,
)


def _title(body: bytes) -> str:
    match = re.search(rb"<title[^>]*>([^<]{0,80})", body, re.I)
    if not match:
        return ""
    return " ".join(match.group(1).decode("utf-8", "replace").split())


def _markers(body: bytes) -> str:
    text = body.decode("utf-8", "replace").lower()
    found = []
    if any(word in text for word in ("passwordtextbox", "authform.cgi", "password_t", 'type="password"')):
        found.append("asks for sign-in")
    if "smtpsendport" in text or 'name="smtp"' in text or "smtp server" in text:
        found.append("SMTP fields found")
    if "address book" in text or "adrslist" in text:
        found.append("address book found")
    return ", ".join(found)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check one copier's web pages.")
    parser.add_argument("ip")
    parser.add_argument("brand", choices=("hp", "ricoh", "kyocera", "canon"))
    parser.add_argument("--user", default="")
    parser.add_argument("--ask-password", action="store_true")
    args = parser.parse_args()
    password = getpass.getpass("Copier password: ") if args.ask_password else ""
    opener = _opener()
    try:
        status, _body = _request(opener, f"https://{args.ip}/", "", "", basic=False)
        print(f"HTTPS: opened, HTTP {status}")
    except OSError as exc:
        print(f"HTTPS: {_no_answer(exc)}")
    session = _signed_opener(args.ip, args.user, password, args.brand)
    if getattr(session, "trakori_signed_in", False):
        print("Session: signed in")
    else:
        print("Session: not signed in")
    paths = []
    for path in _SMTP_PAGES.get(args.brand, ()):
        paths.append(path)
    for path in _BOOKS.get(args.brand, ()):
        if path not in paths:
            paths.append(path)
    for path in paths:
        url = f"https://{args.ip}{path}"
        try:
            status, body = _request(session, url, "", "", basic=False)
        except OSError as exc:
            print(f"{path}: {_no_answer(exc)}")
            continue
        bits = " ".join(part for part in (_title(body), _markers(body)) if part)
        print(f"{path}: HTTP {status}" + (f" — {bits}" if bits else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
