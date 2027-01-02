import csv
import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class TeamEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.database = self.root / "test.db"
        self.data_dir = self.root / "data"
        self.games_path = self.data_dir / "meta" / "games.csv"
        self.games_path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("""CREATE TABLE games (
                series_id TEXT, game_id TEXT, session TEXT, started_at TEXT,
                team1_id TEXT, team2_id TEXT
            )""")
            connection.execute("""CREATE TABLE picks (
                series_id TEXT, game_id TEXT, session TEXT, team_id TEXT,
                player_id TEXT, player_name TEXT, champion TEXT
            )""")
            connection.executemany(
                "INSERT INTO picks (team_id) VALUES (?)",
                [("101",), ("202",), ("303",), ("404",)],
            )
            connection.commit()
        self.write_games([
            {"title": "lol", "started_at": "2024-01-01", "team1_id": "101", "team1_name": "Old Name",
             "team2_id": "202", "team2_name": "Blue"},
            {"title": "lol", "started_at": "2024-02-01", "team1_id": "101", "team1_name": "Latest Name",
             "team2_id": "", "team2_name": ""},
            {"title": "lol", "started_at": "2024-02-01", "team1_id": "303", "team1_name": "",
             "team2_id": "", "team2_name": ""},
            {"title": "valorant", "started_at": "2024-03-01", "team1_id": "404", "team1_name": "Not League",
             "team2_id": "", "team2_name": ""},
        ])
        self.db_patch = patch.object(main, "DB", self.database)
        self.db_patch.start()
        self.env_patch = patch.dict(os.environ, {"STL_DATA_DIR": str(self.data_dir)})
        self.env_patch.start()
        self.user = {"user_id": 1, "username": "test_player", "role": "player", "display_name": "Demo Jungler"}
        main.app.dependency_overrides[main.auth_module.get_current_user] = lambda: self.user
        main.auth_module.initialize_database(self.database)
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.app.dependency_overrides.clear()
        self.env_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def write_games(self, rows):
        fields = ["title", "started_at", "team1_id", "team1_name", "team2_id", "team2_name"]
        with self.games_path.open("w", encoding="utf-8", newline="") as games_file:
            writer = csv.DictWriter(games_file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_lists_picked_teams_with_latest_league_names(self):
        response = self.client.get("/teams")

        self.assertEqual(200, response.status_code)
        self.assertEqual([
            {"team_id": "101", "name": "Latest Name"},
            {"team_id": "202", "name": "Blue"},
            {"team_id": "303", "name": None},
            {"team_id": "404", "name": None},
        ], response.json())

    def test_missing_configuration_and_csv_are_clear_server_errors(self):
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.get("/teams")
        self.assertEqual(500, response.status_code)
        self.assertIn("STL_DATA_DIR", response.json()["detail"])

        with patch.dict(os.environ, {"STL_DATA_DIR": str(self.root / "missing")}):
            response = self.client.get("/teams")
        self.assertEqual(500, response.status_code)
        self.assertIn("CSV not found", response.json()["detail"])

    def test_missing_database_is_a_clear_server_error(self):
        with patch.object(main, "DB", self.root / "missing.db"):
            response = self.client.get("/teams")

        self.assertEqual(500, response.status_code)
        self.assertIn("Database not found", response.json()["detail"])

    def test_matchup_maps_freshness_fields_and_receipts(self):
        result = ("Champion", 7, 20, 3, 8, "Fading", ["old-1", "old-2"], ["new-1"])
        with patch.object(main.freshness_module, "freshness", return_value=[result]) as freshness:
            response = self.client.get("/matchup", params={"team_id": "101"})

        self.assertEqual(200, response.status_code)
        self.assertEqual([{
            "champion": "Champion",
            "old_count": 7,
            "old_total": 20,
            "new_count": 3,
            "new_total": 8,
            "all_old_count": 0,
            "all_old_total": 0,
            "all_new_count": 0,
            "all_new_total": 0,
            "status": "Fading",
            "old_series": ["old-1", "old-2"],
            "new_series": ["new-1"],
        }], response.json())
        freshness.assert_called_once_with("101")

    def test_matchup_includes_all_team_counts_for_selected_team_date_windows(self):
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("DROP TABLE picks")
            connection.execute("""CREATE TABLE picks (
                series_id TEXT, game_id TEXT, session TEXT, team_id TEXT,
                player_id TEXT, player_name TEXT, champion TEXT
            )""")
            for index in range(29):
                series_id = f"series-{index:02}"
                game_id = "game-1"
                started_at = f"2024-01-{index + 1:02}"
                team1_id, team2_id = (("101", "202") if index % 2 else ("202", "101"))
                connection.execute(
                    "INSERT INTO games VALUES (?, ?, '1', ?, ?, ?)",
                    (series_id, game_id, started_at, team1_id, team2_id),
                )
                champion = "A" if 1 <= index <= 8 or index == 21 else f"Other-{index}"
                connection.execute(
                    "INSERT INTO picks VALUES (?, ?, '1', '101', '', '', ?)",
                    (series_id, game_id, champion),
                )
                if index in (1, 2):
                    connection.execute(
                        "INSERT INTO picks VALUES (?, ?, '1', '202', '', '', 'A')",
                        (series_id, game_id),
                    )
                if index == 1:
                    connection.execute(
                        "INSERT INTO games VALUES (?, 'game-2', '1', ?, '101', '202')",
                        (series_id, started_at),
                    )
                    connection.execute(
                        "INSERT INTO picks VALUES (?, 'game-2', '1', '202', '', '', 'A')",
                        (series_id,),
                    )

            for series_id, started_at in (
                ("extra-old", "2024-01-21"),
                ("extra-new", "2024-01-29"),
                ("spanning", "2024-01-01"),
            ):
                connection.execute(
                    "INSERT INTO games VALUES (?, 'game-1', '1', ?, '303', '404')",
                    (series_id, started_at),
                )
                if series_id == "spanning":
                    connection.execute(
                        "INSERT INTO games VALUES (?, 'game-2', '1', '2024-01-15', '303', '404')",
                        (series_id,),
                    )
            connection.commit()

        with patch.object(main.habits_module, "DB", self.database):
            response = self.client.get("/matchup", params={"team_id": "101"})

        self.assertEqual(200, response.status_code)
        habit = next(row for row in response.json() if row["champion"] == "A")
        self.assertEqual((8, 20, 1, 8), (
            habit["old_count"], habit["old_total"], habit["new_count"], habit["new_total"],
        ))
        self.assertEqual((10, 42, 1, 18), (
            habit["all_old_count"], habit["all_old_total"],
            habit["all_new_count"], habit["all_new_total"],
        ))

    def test_unknown_team_returns_404_without_calculating_freshness(self):
        with patch.object(main.freshness_module, "freshness") as freshness:
            response = self.client.get("/matchup", params={"team_id": "999"})

        self.assertEqual(404, response.status_code)
        self.assertEqual("Unknown team: 999", response.json()["detail"])
        freshness.assert_not_called()

    def test_known_team_with_no_habits_returns_empty_list(self):
        with patch.object(main.freshness_module, "freshness", return_value=[]) as freshness:
            response = self.client.get("/matchup", params={"team_id": "202"})

        self.assertEqual(200, response.status_code)
        self.assertEqual([], response.json())
        freshness.assert_called_once_with("202")

    def test_matchup_is_scoped_to_requested_team(self):
        by_team = {
            "101": [("Red Champion", 1, 20, 1, 8, "Still true", ["old-red"], ["new-red"])],
            "202": [("Blue Champion", 2, 20, 0, 8, "Expired", ["old-blue-1", "old-blue-2"], [])],
        }
        with patch.object(main.freshness_module, "freshness", side_effect=by_team.get) as freshness:
            red = self.client.get("/matchup", params={"team_id": "101"})
            blue = self.client.get("/matchup", params={"team_id": "202"})

        self.assertEqual("Red Champion", red.json()[0]["champion"])
        self.assertEqual("Blue Champion", blue.json()[0]["champion"])
        self.assertEqual(["old-blue-1", "old-blue-2"], blue.json()[0]["old_series"])
        self.assertEqual([unittest.mock.call("101"), unittest.mock.call("202")], freshness.call_args_list)

    def test_cors_allows_only_the_frontend_origin(self):
        allowed = self.client.options("/teams", headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        })
        rejected = self.client.options("/teams", headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        })

        self.assertEqual(200, allowed.status_code)
        self.assertEqual("http://localhost:5173", allowed.headers["access-control-allow-origin"])
        self.assertEqual(400, rejected.status_code)
        self.assertNotIn("access-control-allow-origin", rejected.headers)

    def test_top_level_import_mode_used_by_uvicorn(self):
        backend_dir = str(Path(main.__file__).parent)
        with patch.object(sys, "path", [backend_dir, *sys.path]):
            module = importlib.import_module("main")
            try:
                self.assertTrue(hasattr(module, "app"))
            finally:
                sys.modules.pop("main", None)


if __name__ == "__main__":
    unittest.main()