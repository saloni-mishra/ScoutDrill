import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient

from backend import auth, main
from scripts.seed_users import seed_users


SECRET = "test-only-auth-secret-that-is-at-least-32-characters"


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "auth.db"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("CREATE TABLE picks (team_id TEXT)")
            connection.execute("INSERT INTO picks VALUES ('101')")
            connection.execute("""CREATE TABLE answers (
                answer_id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_id TEXT NOT NULL, player_name TEXT NOT NULL, champion TEXT NOT NULL,
                choice TEXT NOT NULL, confidence TEXT NOT NULL, is_correct INTEGER NOT NULL,
                old_count INTEGER NOT NULL, old_total INTEGER NOT NULL,
                new_count INTEGER NOT NULL, new_total INTEGER NOT NULL,
                old_series TEXT NOT NULL, new_series TEXT NOT NULL,
                answered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")
            connection.execute("""INSERT INTO answers (
                team_id, player_name, champion, choice, confidence, is_correct,
                old_count, old_total, new_count, new_total, old_series, new_series
            ) VALUES ('101', 'Old Name', 'Old Champion', 'Stopped', 'sure', 0,
                1, 5, 0, 3, '["old"]', '["new"]')""")
            connection.commit()

        self.db_patch = patch.object(main, "DB", self.database)
        self.auth_db_patch = patch.object(auth, "DB", self.database)
        self.db_patch.start()
        self.auth_db_patch.start()
        self.env_patch = patch.dict(os.environ, {
            "JWT_SECRET": SECRET,
            "DEMO_AUTH_ENABLED": "false",
        })
        self.env_patch.start()
        main.auth_module.initialize_database(self.database)
        self.players = [
            self.insert_user(1, "player_one", "player", "Demo Jungler"),
            self.insert_user(2, "player_two", "player", "Demo Mid"),
            self.insert_user(3, "demo_player_1", "player", "Demo Jungler"),
        ]
        self.coach = self.insert_user(4, "coach", "coach", "Demo Coach")
        self.demo_coach = self.insert_user(5, "demo_coach", "coach", "Demo Coach")
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.app.dependency_overrides.clear()
        self.env_patch.stop()
        self.auth_db_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def insert_user(self, user_id, username, role, display_name):
        password = "Made-up test password 123!"
        user = {
            "user_id": user_id,
            "username": username,
            "password_hash": auth.hash_password(password),
            "role": role,
            "display_name": display_name,
        }
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute(
                "INSERT INTO users (user_id, username, password_hash, role, display_name) VALUES (?, ?, ?, ?, ?)",
                (user_id, username, user["password_hash"], role, display_name),
            )
            connection.commit()
        user["password"] = password
        return user

    @staticmethod
    def token(user):
        return auth.create_access_token(user)

    def headers(self, user):
        return {"Authorization": f"Bearer {self.token(user)}"}

    @staticmethod
    def habits():
        statuses = ["Still true"] * 3 + ["Fading"] * 3 + ["Expired"] * 3
        return [
            (f"Champion-{index}", 9, 20, 7, 8, status, ["old"], ["new"])
            for index, status in enumerate(statuses)
        ]

    def test_authentication_required_and_expired_tokens_are_rejected(self):
        for path in ("/me", "/teams", "/matchup?team_id=101", "/quiz?team_id=101", "/results"):
            with self.subTest(path=path):
                self.assertEqual(401, self.client.get(path).status_code)
        answer = self.client.post("/answers", json={
            "team_id": "101", "champion": "Champion-0", "choice": "Still picks", "confidence": "sure",
        })
        self.assertEqual(401, answer.status_code)

        expired = jwt.encode({
            "sub": "1",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        }, SECRET, algorithm="HS256")
        response = self.client.get("/me", headers={"Authorization": f"Bearer {expired}"})
        self.assertEqual(401, response.status_code)
        self.assertEqual("Bearer", response.headers["www-authenticate"])

    def test_login_hashes_password_and_returns_authenticated_identity(self):
        response = self.client.post("/login", json={
            "username": self.players[0]["username"],
            "password": self.players[0]["password"],
        })

        self.assertEqual(200, response.status_code)
        body = response.json()
        self.assertEqual("bearer", body["token_type"])
        self.assertEqual("Demo Jungler", body["user"]["display_name"])
        self.assertEqual(1800, body["expires_in"])
        self.assertEqual(body["user"], self.client.get(
            "/me", headers={"Authorization": f"Bearer {body['access_token']}"},
        ).json())
        with closing(sqlite3.connect(self.database)) as connection:
            stored_hash = connection.execute(
                "SELECT password_hash FROM users WHERE username = ?", (self.players[0]["username"],),
            ).fetchone()[0]
        self.assertNotEqual(self.players[0]["password"], stored_hash)
        self.assertTrue(stored_hash.startswith("$argon2id$"))
        rejected = self.client.post("/login", json={
            "username": self.players[0]["username"], "password": "wrong test password",
        })
        self.assertEqual(401, rejected.status_code)

    def test_additive_migration_keeps_history_unlinked(self):
        with closing(sqlite3.connect(self.database)) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(answers)")}
            legacy = connection.execute(
                "SELECT answer_id, user_id, player_name, champion FROM answers"
            ).fetchone()
        self.assertIn("user_id", columns)
        self.assertEqual((1, None, "Old Name", "Old Champion"), legacy)
        auth.initialize_database(self.database)
        auth.initialize_database(self.database)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(1, connection.execute("SELECT COUNT(*) FROM answers").fetchone()[0])

    def test_seed_users_reads_passwords_from_environment_and_hashes_them(self):
        seed_database = Path(self.temp_dir.name) / "seed.db"
        passwords = {
            "DEMO_COACH_PASSWORD": "Invented coach password 123!",
            "DEMO_PLAYER_1_PASSWORD": "Invented jungler password 123!",
            "DEMO_PLAYER_2_PASSWORD": "Invented mid password 123!",
            "DEMO_PLAYER_3_PASSWORD": "Invented support password 123!",
        }
        password_by_username = {
            "demo_coach": passwords["DEMO_COACH_PASSWORD"],
            "demo_player_1": passwords["DEMO_PLAYER_1_PASSWORD"],
            "demo_player_2": passwords["DEMO_PLAYER_2_PASSWORD"],
            "demo_player_3": passwords["DEMO_PLAYER_3_PASSWORD"],
        }
        with patch.dict(os.environ, passwords):
            seed_users(seed_database)
            seed_users(seed_database)
        with closing(sqlite3.connect(seed_database)) as connection:
            rows = connection.execute(
                "SELECT username, role, display_name, password_hash FROM users ORDER BY username"
            ).fetchall()
        self.assertEqual(4, len(rows))
        self.assertEqual(1, sum(role == "coach" for _, role, _, _ in rows))
        self.assertEqual(3, sum(role == "player" for _, role, _, _ in rows))
        for username, _, _, password_hash in rows:
            self.assertTrue(password_hash.startswith("$argon2id$"))
            self.assertTrue(auth.password_hasher.verify(password_by_username[username], password_hash))

    def test_roles_and_player_result_isolation_use_user_ids(self):
        with patch.object(main.freshness_module, "freshness", return_value=self.habits()):
            coach_quiz = self.client.get("/quiz", params={"team_id": "101"}, headers=self.headers(self.coach))
            coach_answer = self.client.post("/answers", json={
                "team_id": "101", "champion": "Champion-0", "choice": "Still picks", "confidence": "sure",
            }, headers=self.headers(self.coach))
            self.assertEqual(403, coach_quiz.status_code)
            self.assertEqual(403, coach_answer.status_code)

            answer = self.client.post("/answers", json={
                "team_id": "101", "player_name": "Demo Mid", "champion": "Champion-0",
                "choice": "Still picks", "confidence": "sure",
            }, headers=self.headers(self.players[0]))
            second_answer = self.client.post("/answers", json={
                "team_id": "101", "champion": "Champion-3", "choice": "Picks less", "confidence": "guessing",
            }, headers=self.headers(self.players[1]))
        self.assertEqual(200, answer.status_code)
        self.assertEqual(200, second_answer.status_code)

        player_one_results = self.client.get("/results", headers=self.headers(self.players[0])).json()
        player_two_results = self.client.get("/results", headers=self.headers(self.players[1])).json()
        coach_results = self.client.get("/results", headers=self.headers(self.coach)).json()
        self.assertEqual([self.players[0]["user_id"]], [row["user_id"] for row in player_one_results])
        self.assertEqual([self.players[1]["user_id"]], [row["user_id"] for row in player_two_results])
        self.assertEqual(3, len(coach_results))
        self.assertIsNone(next(row for row in coach_results if row["answer_id"] == 1)["user_id"])
        new_answer = next(row for row in coach_results if row["answer_id"] != 1)
        self.assertEqual(self.players[0]["user_id"], new_answer["user_id"])
        self.assertEqual(self.players[0]["display_name"], new_answer["player_name"])

    def test_demo_login_is_disabled_by_default_and_rejects_nonlocal_clients(self):
        disabled = self.client.post("/demo-login", json={"role": "coach"})
        self.assertEqual(404, disabled.status_code)

        with patch.dict(os.environ, {"DEMO_AUTH_ENABLED": "true"}):
            remote_client = TestClient(main.app, base_url="http://localhost", client=("203.0.113.9", 51000))
            try:
                remote = remote_client.post("/demo-login", json={"role": "coach"})
            finally:
                remote_client.close()
            self.assertEqual(403, remote.status_code)

            local_client = TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 51000))
            try:
                proxied = local_client.post(
                    "/demo-login", json={"role": "coach"}, headers={"X-Forwarded-For": "127.0.0.1"},
                )
                allowed = local_client.post("/demo-login", json={"role": "coach"})
            finally:
                local_client.close()
        self.assertEqual(403, proxied.status_code)
        self.assertEqual(200, allowed.status_code)
        self.assertEqual("coach", allowed.json()["user"]["role"])


if __name__ == "__main__":
    unittest.main()