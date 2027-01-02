import csv
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class QuizEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.database = self.root / "quiz.db"
        self.data_dir = self.root / "data"
        meta_dir = self.data_dir / "meta"
        meta_dir.mkdir(parents=True)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("CREATE TABLE picks (team_id TEXT)")
            connection.execute("INSERT INTO picks VALUES ('101')")
            connection.commit()
        with (meta_dir / "games.csv").open("w", encoding="utf-8", newline="") as games_file:
            writer = csv.DictWriter(games_file, fieldnames=[
                "title", "started_at", "team1_id", "team1_name", "team2_id", "team2_name",
            ])
            writer.writeheader()
            writer.writerow({
                "title": "lol", "started_at": "2024-01-01",
                "team1_id": "101", "team1_name": "Demo Team",
                "team2_id": "", "team2_name": "",
            })
        self.db_patch = patch.object(main, "DB", self.database)
        self.db_patch.start()
        self.env_patch = patch.dict(os.environ, {"STL_DATA_DIR": str(self.data_dir)})
        self.env_patch.start()
        main.auth_module.initialize_database(self.database)
        self.user = {"user_id": 1, "username": "test_player", "role": "player", "display_name": "Demo Jungler"}
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute(
                "INSERT INTO users (user_id, username, password_hash, role, display_name) VALUES (1, 'test_player', 'not-used', 'player', 'Demo Jungler')"
            )
            connection.commit()
        main.app.dependency_overrides[main.auth_module.get_current_user] = lambda: self.user
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.app.dependency_overrides.clear()
        self.env_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def habits():
        statuses = ["Still true"] * 3 + ["Fading"] * 3 + ["Expired"] * 3 + ["Not enough games"]
        return [
            (f"Champion-{index}", 9, 20, 7, 8, status,
             [f"old-{index}"], [f"new-{index}"])
            for index, status in enumerate(statuses)
        ]

    def test_questions_mix_habits_without_exposing_answers(self):
        habits = self.habits()
        with patch.object(main.freshness_module, "freshness", return_value=habits):
            response = self.client.get("/quiz", params={"team_id": "101"})

        self.assertEqual(200, response.status_code)
        body = response.json()
        self.assertEqual("101", body["team_id"])
        self.assertEqual(8, len(body["questions"]))
        self.assertEqual(8, len({question["champion"] for question in body["questions"]}))
        by_champion = {row[0]: row for row in habits}
        statuses = {by_champion[question["champion"]][5] for question in body["questions"]}
        self.assertEqual({"Still true", "Fading", "Expired"}, statuses)
        for question in body["questions"]:
            self.assertEqual({"champion", "prompt", "choices"}, set(question))
            self.assertEqual("Does Demo Team still pick", question["prompt"].rsplit(" ", 1)[0])
            self.assertEqual(["Still picks", "Picks less", "Stopped"], question["choices"])

    def test_answers_are_graded_saved_and_ordered_with_sure_wrong_first(self):
        habits = self.habits()
        with patch.object(main.freshness_module, "freshness", return_value=habits):
            guessing_wrong = self.client.post("/answers", json={
                "team_id": "101", "player_name": "Demo Jungler", "champion": "Champion-0",
                "choice": "Stopped", "confidence": "guessing",
            })
            sure_wrong = self.client.post("/answers", json={
                "team_id": "101", "player_name": "Demo Support", "champion": "Champion-3",
                "choice": "Stopped", "confidence": "sure",
            })
            right = self.client.post("/answers", json={
                "team_id": "101", "player_name": "Demo Mid", "champion": "Champion-6",
                "choice": "Stopped", "confidence": "guessing",
            })

        self.assertEqual("wrong", guessing_wrong.json()["result"])
        self.assertEqual("wrong", sure_wrong.json()["result"])
        self.assertEqual("right", right.json()["result"])
        self.assertEqual((9, 20, 7, 8, ["old-3"], ["new-3"]), (
            sure_wrong.json()["old_count"], sure_wrong.json()["old_total"],
            sure_wrong.json()["new_count"], sure_wrong.json()["new_total"],
            sure_wrong.json()["old_series"], sure_wrong.json()["new_series"],
        ))

        results = self.client.get("/results")
        self.assertEqual(200, results.status_code)
        rows = results.json()
        self.assertEqual(["Demo Jungler"] * 3, [row["player_name"] for row in rows])
        self.assertEqual([1, 1, 1], [row["user_id"] for row in rows])
        self.assertEqual(["wrong", "wrong", "right"], [row["result"] for row in rows])
        self.assertEqual(["old-3"], rows[0]["old_series"])
        self.assertNotIn("correct_choice", rows[0])

    def test_unknown_team_ineligible_champion_and_insufficient_habits_are_rejected(self):
        with patch.object(main.freshness_module, "freshness") as freshness:
            unknown = self.client.get("/quiz", params={"team_id": "999"})
            self.assertEqual(404, unknown.status_code)
            freshness.assert_not_called()

            with patch.object(main.freshness_module, "freshness", return_value=self.habits()):
                ineligible = self.client.post("/answers", json={
                    "team_id": "101", "player_name": "Demo Jungler", "champion": "Champion-9",
                    "choice": "Stopped", "confidence": "sure",
                })
            self.assertEqual(422, ineligible.status_code)

            with patch.object(main.freshness_module, "freshness", return_value=self.habits()[:7]):
                too_few = self.client.get("/quiz", params={"team_id": "101"})
            self.assertEqual(400, too_few.status_code)
            self.assertIn("eight eligible habits", too_few.json()["detail"])

    def test_invalid_choice_is_rejected_and_player_name_is_server_owned(self):
        with patch.object(main.freshness_module, "freshness", return_value=self.habits()):
            invalid_choice = self.client.post("/answers", json={
                "team_id": "101", "player_name": "Demo Jungler", "champion": "Champion-0",
                "choice": "Maybe", "confidence": "sure",
            })
            blank_name = self.client.post("/answers", json={
                "team_id": "101", "player_name": "  ", "champion": "Champion-0",
                "choice": "Still picks", "confidence": "sure",
            })

        self.assertEqual(422, invalid_choice.status_code)
        self.assertEqual(200, blank_name.status_code)
        result = self.client.get("/results").json()[0]
        self.assertEqual("Demo Jungler", result["player_name"])


if __name__ == "__main__":
    unittest.main()