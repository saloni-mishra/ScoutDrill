import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import auth


DB = ROOT / "scoutdrill.db"
ACCOUNTS = (
    ("demo_coach", "coach", "Demo Coach", "DEMO_COACH_PASSWORD"),
    ("demo_player_1", "player", "Demo Jungler", "DEMO_PLAYER_1_PASSWORD"),
    ("demo_player_2", "player", "Demo Mid", "DEMO_PLAYER_2_PASSWORD"),
    ("demo_player_3", "player", "Demo Support", "DEMO_PLAYER_3_PASSWORD"),
)


def seed_users(db_path=DB):
    passwords = {username: os.environ.get(env_name, "") for username, _, _, env_name in ACCOUNTS}
    missing = [env_name for *_, env_name in ACCOUNTS if not os.environ.get(env_name)]
    if missing:
        raise ValueError(f"Set these password values in .env before seeding: {', '.join(missing)}")
    if any(len(password) < 12 for password in passwords.values()):
        raise ValueError("Every demo password must be at least 12 characters")

    auth.initialize_database(db_path)
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            for username, role, display_name, _ in ACCOUNTS:
                connection.execute("""INSERT INTO users (username, password_hash, role, display_name)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(username) DO UPDATE SET
                        password_hash = excluded.password_hash,
                        role = excluded.role,
                        display_name = excluded.display_name""", (
                    username, auth.hash_password(passwords[username]), role, display_name,
                ))


if __name__ == "__main__":
    try:
        seed_users()
    except (OSError, sqlite3.Error, ValueError) as error:
        raise SystemExit(f"Could not seed users: {error}") from error
    print("Seeded one coach and three demo players.")