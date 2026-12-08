"""Secure CLI for creating or promoting an administrator account without hardcoded defaults.

Usage:
  cd backend
  python -m app.database.create_admin --email admin@college.edu --name "FDP Coordinator"
  (Prompts securely for password via getpass without echoing to terminal or shell history.)
"""

import argparse
import getpass
import sys

from app.database.db import init_db
from app.services.auth_service import create_admin_user
from app.utils.validators import ApiError


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Provision or promote an administrator account in SQLite."
    )
    parser.add_argument("--email", required=True, help="Administrator email address")
    parser.add_argument("--name", default="FDP Administrator", help="Display name")
    parser.add_argument(
        "--db-path", default=None, help="Optional override path to SQLite database"
    )
    args = parser.parse_args()

    password = getpass.getpass("Admin password (min 8 chars, upper+lower+digit): ")
    confirm = getpass.getpass("Confirm admin password: ")
    if password != confirm:
        print("Error: Passwords do not match.", file=sys.stderr)
        return 1

    init_db(args.db_path)
    try:
        user, action = create_admin_user(
            name=args.name, email=args.email, password=password, db_path=args.db_path
        )
    except ApiError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1

    print(
        f"Admin user {action}: id={user['id']} email={user['email']} role={user['role']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
