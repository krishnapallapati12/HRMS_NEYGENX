import os
import sqlite3
import sys
from uuid import uuid4

from app.main import get_db, hash_password, initialize_database, now_utc


def main() -> None:
    email = os.environ.get("HRMS_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("HRMS_ADMIN_PASSWORD", "")
    full_name = os.environ.get("HRMS_ADMIN_NAME", "HRMS Administrator").strip()
    if not email or len(password) < 12:
        raise SystemExit(
            "Set HRMS_ADMIN_EMAIL and HRMS_ADMIN_PASSWORD (at least 12 characters) before bootstrapping."
        )

    initialize_database()
    try:
        with get_db() as db:
            db.execute(
                """
                INSERT INTO users
                    (id, company_id, full_name, email, password_hash, role, status, created_at)
                VALUES (?, NULL, ?, ?, ?, 'admin', 'active', ?)
                """,
                (str(uuid4()), full_name, email, hash_password(password), now_utc().isoformat()),
            )
    except sqlite3.IntegrityError as exc:
        raise SystemExit("That email already has an account; no administrator was created.") from exc

    print(f"Administrator account created for {email}.")


if __name__ == "__main__":
    main()
