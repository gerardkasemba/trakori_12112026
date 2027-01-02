"""Run one Field Tool job on the server. Copier HTTP goes back to the laptop."""
from __future__ import annotations

from typing import Any

from . import field
from .copierlink import JobRelay, use


def run(kind: str, payload: dict[str, Any], relay: JobRelay) -> dict[str, Any]:
    use(relay)
    try:
        printer = payload.get("printer") if isinstance(payload.get("printer"), dict) else {}
        user = str(payload.get("user") or "admin")
        password = str(payload.get("password") or "")
        if kind == "pull":
            return {"profile": field.pull_known(printer, user, password)}
        if kind == "pull_book":
            return {"book": field.pull_book_known(printer, user, password)}
        if kind == "pull_smtp":
            return {"smtp": field.pull_smtp_known(printer, user, password)}
        if kind == "push":
            profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
            return {"result": field.push_known(
                profile, printer, user, password,
                smtp_password=str(payload.get("smtp_password") or ""),
                folder_password=str(payload.get("folder_password") or ""),
                move_book=bool(payload.get("move_book")),
                move_smtp=bool(payload.get("move_smtp")),
            )}
        if kind == "write_smtp":
            profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
            return {"message": field.write_smtp_known(
                profile, printer, user, password, str(payload.get("smtp_password") or ""),
            )}
        if kind == "write_closed":
            changes = payload.get("changes") if isinstance(payload.get("changes"), dict) else {}
            return {"message": field.write_closed_known(printer, user, password, changes)}
        raise field.FieldError("That Field Tool job is not supported.")
    finally:
        use(None)
        relay.close()
