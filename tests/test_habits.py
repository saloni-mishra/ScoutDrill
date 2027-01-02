import io
import runpy
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from backend import freshness, habits as habits_module


class FreshnessTests(unittest.TestCase):
    def classify(self, habit):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "test.db"
            self.create_database(database_path)
            with patch.object(habits_module, "habits_with_series",
                              return_value=[(*habit, [], [])]) as get_habits, \
                    patch.object(habits_module, "DB", database_path):
                result = freshness.freshness("team-1")
        get_habits.assert_called_once_with("team-1")
        return result[0]

    @staticmethod
    def create_database(database_path):
        with closing(sqlite3.connect(database_path)) as connection:
            connection.executescript("""
                CREATE TABLE games (
                    series_id TEXT, game_id TEXT, session TEXT, started_at TEXT
                );
                CREATE TABLE picks (
                    series_id TEXT, game_id TEXT, session TEXT, team_id TEXT, champion TEXT
                );
            """)
            connection.commit()

    def populate_history(self, database_path, team_id="team-1"):
        with closing(sqlite3.connect(database_path)) as connection:
            for index in range(29):
                series_id = f"series-{28 - index:02}"
                game_id = f"game-{index}"
                started_at = f"2024-01-{index + 1:02}"
                connection.execute(
                    "INSERT INTO games VALUES (?, ?, '1', ?)",
                    (series_id, game_id, started_at),
                )
                champion = "A" if index == 0 or 1 <= index <= 10 or index == 21 else f"Other-{index}"
                connection.execute(
                    "INSERT INTO picks VALUES (?, ?, '1', ?, ?)",
                    (series_id, game_id, team_id, champion),
                )
                if index == 1:
                    connection.execute(
                        "INSERT INTO games VALUES (?, 'game-duplicate', '1', ?)",
                        (series_id, started_at),
                    )
                    connection.execute(
                        "INSERT INTO picks VALUES (?, 'game-duplicate', '1', ?, 'A')",
                        (series_id, team_id),
                    )
                if index == 2:
                    connection.execute(
                        "INSERT INTO picks VALUES (?, ?, '1', 'team-2', 'A')",
                        (series_id, game_id),
                    )
            connection.commit()

    def test_still_true_threshold_and_values_on_either_side(self):
        cases = (
            (("A", 4, 10, 6, 20), "Still true"),
            (("A", 4, 10, 7, 20), "Still true"),
            (("A", 4, 10, 5, 20), "Fading"),
        )

        for habit, expected_status in cases:
            with self.subTest(habit=habit):
                result = self.classify(habit)
            self.assertEqual((*habit, expected_status, [], []), result)

    def test_fading_threshold_and_values_on_either_side(self):
        cases = (
            (("A", 5, 10, 2, 10), "Fading"),
            (("A", 5, 10, 5, 20), "Fading"),
            (("A", 5, 10, 3, 20), "Expired"),
        )

        for habit, expected_status in cases:
            with self.subTest(habit=habit):
                result = self.classify(habit)
            self.assertEqual((*habit, expected_status, [], []), result)

    def test_recent_series_cutoff_precedes_rate_comparison(self):
        too_few = self.classify(("A", 10, 20, 0, 4))
        enough = self.classify(("A", 10, 20, 0, 5))

        self.assertEqual("Not enough games", too_few[-3])
        self.assertEqual("Expired", enough[-3])

    def test_no_habits_returns_empty_result(self):
        with patch.object(habits_module, "habits_with_series", return_value=[]):
            self.assertEqual([], freshness.freshness("team-1"))

    def test_series_receipts_match_count_windows_in_date_order(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "test.db"
            self.create_database(database_path)
            self.populate_history(database_path)

            with patch.object(habits_module, "DB", database_path):
                result = freshness.freshness("team-1")

        self.assertEqual(1, len(result))
        champion, old, old_total, new, new_total, status, old_series, new_series = result[0]
        self.assertEqual(("A", 10, 20, 1, 8, "Expired"),
                         (champion, old, old_total, new, new_total, status))
        self.assertEqual([f"series-{index:02}" for index in range(27, 17, -1)], old_series)
        self.assertEqual(["series-07"], new_series)
        self.assertEqual(old, len(old_series))
        self.assertEqual(new, len(new_series))

    def test_direct_script_prints_lyon_from_synthetic_database(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "test.db"
            self.create_database(database_path)
            self.populate_history(database_path, "54198")
            output = io.StringIO()
            backend_directory = str(Path(freshness.__file__).parent)

            with patch.object(habits_module, "DB", database_path), \
                    patch.dict(sys.modules, {"habits": habits_module}), \
                    patch.object(sys, "path", [backend_directory, *sys.path]), \
                    redirect_stdout(output):
                runpy.run_path(freshness.__file__, run_name="__main__")

        self.assertIn("LYON (54198)", output.getvalue())
        self.assertIn("A: 10/20 -> 1/8 (Expired)", output.getvalue())
        self.assertIn("old series-27", output.getvalue())
        self.assertIn("new series-07", output.getvalue())


if __name__ == "__main__":
    unittest.main()