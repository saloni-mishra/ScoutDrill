import csv
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import zstandard

from scripts.load_bans import (
    ImportResult,
    get_data_dir,
    iter_feed_events,
    main,
    read_series_index,
    read_valid_game_keys,
    refresh_bans,
    replay_series_bans,
)


class LoadBansFeedTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_csv(self, path, fieldnames, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    def write_feed(self, path, envelopes):
        path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(json.dumps(envelope) for envelope in envelopes) + "\n"
        path.write_bytes(zstandard.ZstdCompressor().compress(content.encode("utf-8")))

    def ban_event(self, event_type, game_id, team_id, champion_id, champion, event_id):
        return {
            "id": event_id,
            "type": event_type,
            "actor": {"type": "team", "id": team_id},
            "target": {
                "type": "character",
                "id": champion_id,
                "state": {"id": champion_id, "name": champion},
            },
            "seriesStateDelta": {"games": [{"id": game_id}]},
        }

    def write_import_metadata(self, feed_rows, game_rows):
        self.write_csv(self.data_dir / "lol" / "series.csv", ["series_id", "file"], feed_rows)
        self.write_csv(
            self.data_dir / "meta" / "games.csv",
            ["title", "series_id", "game_id", "session", "session_valid", "team1_id", "team2_id"],
            game_rows,
        )

    def create_database(self, database_path, incompatible_bans=False, include_bans=True):
        with closing(sqlite3.connect(database_path)) as db:
            with db:
                db.execute("""CREATE TABLE games (
                    series_id TEXT, game_id TEXT, session TEXT, started_at TEXT,
                    patch TEXT, team1_id TEXT, team2_id TEXT)""")
                db.execute("""CREATE TABLE picks (
                    series_id TEXT, game_id TEXT, session TEXT, team_id TEXT,
                    player_id TEXT, player_name TEXT, champion TEXT)""")
                db.execute("INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?)",
                           ("existing", "game", "1", "started", "patch", "team1", "team2"))
                db.execute("INSERT INTO picks VALUES (?, ?, ?, ?, ?, ?, ?)",
                           ("existing", "game", "1", "team", "player", "Player", "Champion"))
                if not include_bans:
                    return
                if incompatible_bans:
                    db.execute("CREATE TABLE bans (series_id TEXT, wrong_column TEXT)")
                    db.execute("INSERT INTO bans VALUES (?, ?)", ("keep", "legacy"))
                else:
                    db.execute("""CREATE TABLE bans (
                        series_id TEXT, game_id TEXT, session TEXT,
                        team_id TEXT, champion TEXT)""")
                    db.execute("INSERT INTO bans VALUES (?, ?, ?, ?, ?)",
                               ("old", "old-game", "1", "old-team", "Old Champion"))

    def read_table(self, database_path, table):
        with closing(sqlite3.connect(database_path)) as db:
            return db.execute(f"SELECT * FROM {table}").fetchall()

    def valid_game_row(
            self,
            series_id,
            game_id,
            session="1",
            team1_id="",
            team2_id="",
            session_valid="True",
    ):
        return {
            "title": "lol",
            "series_id": series_id,
            "game_id": game_id,
            "session": session,
            "session_valid": session_valid,
            "team1_id": team1_id,
            "team2_id": team2_id,
        }

    def feed_envelopes(self, events):
        return [
            {"events": [{"type": "grid-started-feed"}]},
            {"events": events},
            {"events": [{"type": "grid-ended-feed"}]},
        ]

    def test_data_directory_requires_configuration_and_exists(self):
        with self.assertRaisesRegex(ValueError, "STL_DATA_DIR"):
            get_data_dir({})

        self.assertEqual(self.data_dir, get_data_dir({"STL_DATA_DIR": str(self.data_dir)}))
        with self.assertRaises(FileNotFoundError):
            get_data_dir({"STL_DATA_DIR": str(self.data_dir / "missing")})

    def test_reads_indexed_league_feed_path(self):
        feed_path = self.data_dir / "lol" / "events_123_grid.jsonl.zst"
        feed_path.parent.mkdir(parents=True)
        feed_path.touch()
        self.write_csv(
            self.data_dir / "lol" / "series.csv",
            ["series_id", "file"],
            [{"series_id": "123", "file": "lol/events_123_grid.jsonl.zst"}],
        )

        self.assertEqual([("123", feed_path.resolve())], read_series_index(self.data_dir))

    def test_valid_game_keys_filter_title_and_session_validity(self):
        self.write_csv(
            self.data_dir / "meta" / "games.csv",
            ["title", "series_id", "game_id", "session", "session_valid"],
            [
                {"title": "lol", "series_id": "1", "game_id": "g1", "session": "1", "session_valid": "True"},
                {"title": "lol", "series_id": "1", "game_id": "g2", "session": "2", "session_valid": "False"},
                {"title": "val", "series_id": "2", "game_id": "g3", "session": "1", "session_valid": "True"},
            ],
        )

        self.assertEqual({("1", "g1", "1")}, read_valid_game_keys(self.data_dir))

    def test_stream_preserves_event_order_and_numbers_feed_sessions(self):
        feed_path = self.data_dir / "events.zst"
        self.write_feed(
            feed_path,
            [
                {"sequenceNumber": 1, "events": [{"type": "grid-started-feed"}, {"type": "first"}]},
                {"sequenceNumber": 2, "events": [{"type": "grid-ended-feed"}, {"type": "grid-started-feed"}]},
                {"sequenceNumber": 1, "events": [{"type": "second"}, {"type": "grid-ended-feed"}]},
            ],
        )

        self.assertEqual(
            [
                (1, "grid-started-feed"),
                (1, "first"),
                (1, "grid-ended-feed"),
                (2, "grid-started-feed"),
                (2, "second"),
                (2, "grid-ended-feed"),
            ],
            [(session, event["type"]) for session, event in iter_feed_events(feed_path)],
        )

    def test_replay_isolates_bans_by_game_and_session_and_skips_invalid_games(self):
        valid_keys = {
            ("series", "game-1", "1"),
            ("series", "game-2", "1"),
            ("series", "game-1", "2"),
        }
        events = [
            (1, self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "A", "1")),
            (1, self.ban_event("team-banned-character", "game-2", "team-a", "champ-a", "A", "2")),
            (2, self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "A", "3")),
            (2, self.ban_event("team-banned-character", "invalid-game", "team-a", "champ-x", "X", "4")),
            (1, self.ban_event("team-!banned-character", "game-2", "team-a", "champ-a", "A", "5")),
        ]

        bans = replay_series_bans("series", events, valid_keys)

        self.assertEqual(
            [("game-1", "1"), ("game-1", "2")],
            [(ban.game_id, ban.session) for ban in bans],
        )

    def test_replay_handles_repeated_ban_undo_and_reban_in_order(self):
        valid_keys = {("series", "game-1", "1")}
        events = [
            (1, self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "First", "1")),
            (1, self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "Second", "2")),
            (1, self.ban_event("team-!banned-character", "game-1", "team-a", "champ-a", "Second", "3")),
            (1, self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "Reban", "4")),
            (1, self.ban_event("team-!banned-character", "game-1", "team-a", "champ-a", "Reban", "5")),
        ]

        bans = replay_series_bans("series", events, valid_keys)

        self.assertEqual(["First"], [ban.champion for ban in bans])

    def test_replay_rejects_unmatched_undo(self):
        valid_keys = {("series", "game-1", "1")}
        undo = self.ban_event("team-!banned-character", "game-1", "team-a", "champ-a", "A", "undo")

        with self.assertRaisesRegex(ValueError, "Unmatched ban reversal"):
            replay_series_bans("series", [(1, undo)], valid_keys)

    def test_replay_rejects_ambiguous_game_context(self):
        valid_keys = {("series", "game-1", "1"), ("series", "game-2", "1")}
        undo = self.ban_event("team-!banned-character", "game-1", "team-a", "champ-a", "A", "undo")
        undo["seriesStateDelta"]["games"].append({"id": "game-2"})

        with self.assertRaisesRegex(ValueError, "Ambiguous game context"):
            replay_series_bans("series", [(1, undo)], valid_keys)

    def test_refresh_is_repeatable_and_preserves_games_and_picks(self):
        feed_path = self.data_dir / "lol" / "events_series_grid.jsonl.zst"
        ban = self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "A", "ban")
        self.write_feed(feed_path, self.feed_envelopes([ban]))
        self.write_import_metadata(
            [{"series_id": "series", "file": "lol/events_series_grid.jsonl.zst"}],
            [self.valid_game_row("series", "game-1")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)

        self.assertEqual(1, refresh_bans(self.data_dir, database_path).ban_count)
        first_rows = self.read_table(database_path, "bans")
        self.assertCountEqual(
            [
                ("old", "old-game", "1", "old-team", "Old Champion"),
                ("series", "game-1", "1", "team-a", "A"),
            ],
            first_rows,
        )
        self.assertEqual(1, refresh_bans(self.data_dir, database_path).ban_count)
        self.assertEqual(first_rows, self.read_table(database_path, "bans"))
        self.assertEqual(
            [("existing", "game", "1", "started", "patch", "team1", "team2")],
            self.read_table(database_path, "games"),
        )
        self.assertEqual(
            [("existing", "game", "1", "team", "player", "Player", "Champion")],
            self.read_table(database_path, "picks"),
        )

    def test_refresh_creates_bans_table_without_changing_other_tables(self):
        feed_path = self.data_dir / "lol" / "events_series_grid.jsonl.zst"
        ban = self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "A", "ban")
        self.write_feed(feed_path, self.feed_envelopes([ban]))
        self.write_import_metadata(
            [{"series_id": "series", "file": "lol/events_series_grid.jsonl.zst"}],
            [self.valid_game_row("series", "game-1")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path, include_bans=False)

        self.assertEqual(1, refresh_bans(self.data_dir, database_path).ban_count)
        self.assertEqual([("series", "game-1", "1", "team-a", "A")],
                         self.read_table(database_path, "bans"))
        with closing(sqlite3.connect(database_path)) as db:
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual({"games", "picks", "bans"}, tables)

    def test_refresh_filters_team_from_either_column_and_preserves_unselected_series(self):
        series_specs = [
            ("team1", "game-1", "team-target", "team-other", True),
            ("team2", "game-2", "team-other", "team-target", True),
            ("invalid", "game-3", "team-target", "team-other", False),
            ("unselected", "game-4", "team-other", "team-another", True),
        ]
        feed_rows = []
        game_rows = []
        for series_id, game_id, _, _, valid in series_specs:
            relative_feed = f"lol/events_{series_id}_grid.jsonl.zst"
            feed_rows.append({"series_id": series_id, "file": relative_feed})
            ban = self.ban_event(
                "team-banned-character", game_id, "team-target", f"champ-{series_id}", series_id,
                f"ban-{series_id}",
            )
            self.write_feed(self.data_dir / relative_feed, self.feed_envelopes([ban]))
        for series_id, game_id, team1_id, team2_id, valid in series_specs:
            game_row = self.valid_game_row(
                series_id,
                game_id,
                team1_id=team1_id,
                team2_id=team2_id,
                session_valid="True" if valid else "False",
            )
            game_rows.append(game_row)
        self.write_import_metadata(feed_rows, game_rows)

        database_path = self.data_dir / "test.db"
        self.create_database(database_path)
        with closing(sqlite3.connect(database_path)) as db:
            db.execute("UPDATE bans SET series_id = 'unselected'")
            db.commit()

        result = refresh_bans(self.data_dir, database_path, team_id="team-target")

        self.assertEqual(("team1", "team2", "invalid"), result.loaded_series)
        self.assertEqual(2, result.ban_count)
        self.assertEqual((), result.skipped_series)
        self.assertCountEqual(
            [
                ("unselected", "old-game", "1", "old-team", "Old Champion"),
                ("team1", "game-1", "1", "team-target", "team1"),
                ("team2", "game-2", "1", "team-target", "team2"),
            ],
            self.read_table(database_path, "bans"),
        )

    def test_main_accepts_team_option(self):
        result = ImportResult(
            2,
            ("series",),
            (("failed", "FileNotFoundError: missing feed"),),
            ((0, 2), (1, 1)),
            ("Unknown Champion",),
        )
        output = io.StringIO()
        with patch("scripts.load_bans.get_data_dir", return_value=self.data_dir), \
                patch("scripts.load_bans.refresh_bans", return_value=result) as refresh, \
                redirect_stdout(output):
            main(["--team", "team-123"])

        refresh.assert_called_once_with(self.data_dir, team_id="team-123")
        self.assertIn("Loaded series (1):", output.getvalue())
        self.assertIn("Skipped series (1):", output.getvalue())
        self.assertIn("failed: FileNotFoundError: missing feed", output.getvalue())
        self.assertIn("0 bans: 2 games", output.getvalue())
        self.assertIn("Unknown Champion", output.getvalue())

    def test_main_reports_unavailable_picks_comparison(self):
        output = io.StringIO()
        with patch("scripts.load_bans.get_data_dir", return_value=self.data_dir), \
                patch("scripts.load_bans.refresh_bans", return_value=ImportResult(0, (), (), (), None)), \
                redirect_stdout(output):
            main([])

        self.assertIn("Champion names missing from picks: unavailable", output.getvalue())

    def test_refresh_reports_valid_games_with_zero_bans_and_unmatched_champions(self):
        feed_path = self.data_dir / "lol" / "events_series_grid.jsonl.zst"
        ban = self.ban_event(
            "team-banned-character", "game-1", "team-a", "champ-a", "Unknown Champion", "ban"
        )
        self.write_feed(feed_path, self.feed_envelopes([ban]))
        self.write_import_metadata(
            [{"series_id": "series", "file": "lol/events_series_grid.jsonl.zst"}],
            [
                self.valid_game_row("series", "game-1"),
                self.valid_game_row("series", "game-2"),
                self.valid_game_row("series", "game-3"),
            ],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)

        result = refresh_bans(self.data_dir, database_path)

        self.assertEqual(((0, 2), (1, 1)), result.games_by_ban_count)
        self.assertEqual(("Unknown Champion",), result.unmatched_champions)

    def test_refresh_reports_when_picks_table_is_missing(self):
        feed_path = self.data_dir / "lol" / "events_series_grid.jsonl.zst"
        ban = self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "A", "ban")
        self.write_feed(feed_path, self.feed_envelopes([ban]))
        self.write_import_metadata(
            [{"series_id": "series", "file": "lol/events_series_grid.jsonl.zst"}],
            [self.valid_game_row("series", "game-1")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)
        with closing(sqlite3.connect(database_path)) as db:
            db.execute("DROP TABLE picks")
            db.commit()

        result = refresh_bans(self.data_dir, database_path)

        self.assertIsNone(result.unmatched_champions)

    def test_refresh_skips_malformed_series_and_continues(self):
        first_feed = self.data_dir / "lol" / "events_first_grid.jsonl.zst"
        self.write_feed(
            first_feed,
            self.feed_envelopes([
                self.ban_event("team-banned-character", "game-1", "team-a", "champ-a", "A", "ban")
            ]),
        )
        second_feed = self.data_dir / "lol" / "events_second_grid.jsonl.zst"
        second_feed.write_bytes(zstandard.ZstdCompressor().compress(b"{not json}\n"))
        self.write_import_metadata(
            [
                {"series_id": "first", "file": "lol/events_first_grid.jsonl.zst"},
                {"series_id": "second", "file": "lol/events_second_grid.jsonl.zst"},
            ],
            [self.valid_game_row("first", "game-1"), self.valid_game_row("second", "game-2")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)
        with closing(sqlite3.connect(database_path)) as db:
            db.execute("UPDATE bans SET series_id = 'second'")
            db.commit()

        result = refresh_bans(self.data_dir, database_path)

        self.assertEqual(("first",), result.loaded_series)
        self.assertEqual(["second"], [series_id for series_id, _ in result.skipped_series])
        self.assertIn("Invalid JSON", result.skipped_series[0][1])
        self.assertCountEqual(
            [
                ("first", "game-1", "1", "team-a", "A"),
                ("second", "old-game", "1", "old-team", "Old Champion"),
            ],
            self.read_table(database_path, "bans"),
        )
        self.assertEqual(1, len(self.read_table(database_path, "games")))
        self.assertEqual(1, len(self.read_table(database_path, "picks")))

    def test_refresh_rolls_back_on_unmatched_undo(self):
        feed_path = self.data_dir / "lol" / "events_series_grid.jsonl.zst"
        undo = self.ban_event("team-!banned-character", "game-1", "team-a", "champ-a", "A", "undo")
        self.write_feed(feed_path, self.feed_envelopes([undo]))
        self.write_import_metadata(
            [{"series_id": "series", "file": "lol/events_series_grid.jsonl.zst"}],
            [self.valid_game_row("series", "game-1")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)
        original_bans = self.read_table(database_path, "bans")

        result = refresh_bans(self.data_dir, database_path)

        self.assertEqual((), result.loaded_series)
        self.assertEqual("series", result.skipped_series[0][0])
        self.assertIn("Unmatched ban reversal", result.skipped_series[0][1])
        self.assertEqual(original_bans, self.read_table(database_path, "bans"))

    def test_refresh_rejects_incompatible_bans_schema_without_replacing_rows(self):
        feed_path = self.data_dir / "lol" / "events_series_grid.jsonl.zst"
        self.write_feed(feed_path, self.feed_envelopes([]))
        self.write_import_metadata(
            [{"series_id": "series", "file": "lol/events_series_grid.jsonl.zst"}],
            [self.valid_game_row("series", "game-1")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path, incompatible_bans=True)
        original_bans = self.read_table(database_path, "bans")

        with self.assertRaisesRegex(ValueError, "Incompatible bans table schema"):
            refresh_bans(self.data_dir, database_path)

        self.assertEqual(original_bans, self.read_table(database_path, "bans"))
        self.assertEqual(1, len(self.read_table(database_path, "games")))
        self.assertEqual(1, len(self.read_table(database_path, "picks")))

    def test_refresh_skips_missing_feed_preserves_old_bans_and_continues(self):
        good_feed = self.data_dir / "lol" / "events_good_grid.jsonl.zst"
        good_ban = self.ban_event(
            "team-banned-character", "game-2", "team-b", "champ-b", "B", "ban"
        )
        self.write_feed(good_feed, self.feed_envelopes([good_ban]))
        self.write_import_metadata(
            [
                {"series_id": "missing", "file": "lol/missing.jsonl.zst"},
                {"series_id": "good", "file": "lol/events_good_grid.jsonl.zst"},
            ],
            [self.valid_game_row("missing", "game-1"), self.valid_game_row("good", "game-2")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)
        with closing(sqlite3.connect(database_path)) as db:
            db.execute("UPDATE bans SET series_id = 'missing'")
            db.commit()

        result = refresh_bans(self.data_dir, database_path)

        self.assertEqual(("good",), result.loaded_series)
        self.assertEqual(["missing"], [series_id for series_id, _ in result.skipped_series])
        self.assertIn("FileNotFoundError", result.skipped_series[0][1])
        self.assertCountEqual(
            [
                ("missing", "old-game", "1", "old-team", "Old Champion"),
                ("good", "game-2", "1", "team-b", "B"),
            ],
            self.read_table(database_path, "bans"),
        )

    def test_refresh_rolls_back_failed_series_database_write_and_continues(self):
        failed_feed = self.data_dir / "lol" / "events_failed_grid.jsonl.zst"
        failed_ban = self.ban_event(
            "team-banned-character", "game-1", "team-a", "champ-a", "A", "ban-failed"
        )
        self.write_feed(failed_feed, self.feed_envelopes([failed_ban]))
        good_feed = self.data_dir / "lol" / "events_good_grid.jsonl.zst"
        good_ban = self.ban_event(
            "team-banned-character", "game-2", "team-b", "champ-b", "B", "ban-good"
        )
        self.write_feed(good_feed, self.feed_envelopes([good_ban]))
        self.write_import_metadata(
            [
                {"series_id": "failed", "file": "lol/events_failed_grid.jsonl.zst"},
                {"series_id": "good", "file": "lol/events_good_grid.jsonl.zst"},
            ],
            [self.valid_game_row("failed", "game-1"), self.valid_game_row("good", "game-2")],
        )
        database_path = self.data_dir / "test.db"
        self.create_database(database_path)
        with closing(sqlite3.connect(database_path)) as db:
            db.execute("UPDATE bans SET series_id = 'failed'")
            db.execute("""CREATE TRIGGER reject_failed_series BEFORE INSERT ON bans
                WHEN NEW.series_id = 'failed'
                BEGIN SELECT RAISE(ABORT, 'intentional series insert failure'); END""")
            db.commit()

        result = refresh_bans(self.data_dir, database_path)

        self.assertEqual(("good",), result.loaded_series)
        self.assertEqual("failed", result.skipped_series[0][0])
        self.assertIn("intentional series insert failure", result.skipped_series[0][1])
        self.assertCountEqual(
            [
                ("failed", "old-game", "1", "old-team", "Old Champion"),
                ("good", "game-2", "1", "team-b", "B"),
            ],
            self.read_table(database_path, "bans"),
        )


if __name__ == "__main__":
    unittest.main()