"""Create the Scans share after Windows has asked for permission."""
from __future__ import annotations


def main() -> int:
    from .config import db_path
    from .db import DB
    from .scans import provision_share

    db = DB(db_path())
    try:
        provision_share(db)
        return 1 if db.setting("scan_share_error") else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
