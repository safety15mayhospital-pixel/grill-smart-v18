from pathlib import Path
from datetime import datetime
import getpass
import hashlib
import secrets
import sqlite3
import sys

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "grill_smart.db"
BACKUP_DIR = BASE_DIR / "backups"


def main() -> int:
    print("GRILL SMART - ADMIN PASSWORD RESET")
    print("Stop the Grill Smart server before continuing.\n")
    if not DB_PATH.is_file():
        print(f"Database not found: {DB_PATH}")
        print("Put this file beside server.py in the grill-smart folder.")
        return 1

    new_password = getpass.getpass("Enter new admin password (8+ characters): ")
    if len(new_password) < 8:
        print("Password must contain at least 8 characters.")
        return 1
    confirm = getpass.getpass("Confirm new password: ")
    if new_password != confirm:
        print("Passwords do not match.")
        return 1

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = BACKUP_DIR / f"before-admin-password-reset-{stamp}.db"

    try:
        with sqlite3.connect(DB_PATH, timeout=15) as conn:
            conn.execute("PRAGMA busy_timeout=15000")
            # Make a consistent SQLite backup before changing credentials.
            backup = sqlite3.connect(backup_path)
            try:
                conn.backup(backup)
            finally:
                backup.close()

            row = conn.execute(
                "SELECT id FROM users WHERE username=? AND role='admin' AND active=1",
                ("admin",),
            ).fetchone()
            if row is None:
                print("No active admin account named 'admin' was found.")
                backup_path.unlink(missing_ok=True)
                return 1

            salt = secrets.token_bytes(16)
            digest = hashlib.pbkdf2_hmac(
                "sha256", new_password.encode("utf-8"), salt, 310_000
            )
            stored = salt.hex() + "$" + digest.hex()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE users SET password_hash=? WHERE id=?",
                (stored, row[0]),
            )
            conn.commit()

        print("\nAdmin password reset successfully.")
        print("Username: admin")
        print("Your new password is the one you just entered.")
        print(f"Backup created: {backup_path}")
        print("Start the server again and sign in.")
        return 0
    except sqlite3.Error as exc:
        print(f"Database error: {exc}")
        print("No password change was confirmed. Check the database and backup folder.")
        return 1
    except OSError as exc:
        print(f"File error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
