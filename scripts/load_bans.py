import argparse
import csv
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def get_data_dir(environ: Mapping[str, str] | None = None) -> Path:
    environment = os.environ if environ is None else environ
    configured_dir = environment.get("STL_DATA_DIR")
    if not configured_dir:
        raise ValueError("STL_DATA_DIR must point to the GRID data repository")

    data_dir = Path(configured_dir).expanduser()
    if not data_dir.is_dir():
        raise FileNotFoundError(f"STL_DATA_DIR is not a directory: {data_dir}")
    return data_dir


def read_series_index(data_dir: Path) -> list[tuple[str, Path]]:
    index_path = data_dir / "lol" / "series.csv"
    if not index_path.is_file():
        raise FileNotFoundError(f"League series index not found: {index_path}")

    feeds = []
    seen_series_ids = set()
    with index_path.open(encoding="utf-8", newline="") as index_file:
        reader = csv.DictReader(index_file)
        required_columns = {"series_id", "file"}
        if reader.fieldnames is None or not required_columns.issubset(reader.fieldnames):
            raise ValueError(f"League series index is missing columns: {index_path}")

        root = data_dir.resolve()
        for line_number, row in enumerate(reader, start=2):
            series_id = (row.get("series_id") or "").strip()
            relative_feed = (row.get("file") or "").strip()
            if not series_id or not relative_feed:
                raise ValueError(f"Missing series_id or file at {index_path}:{line_number}")
            if series_id in seen_series_ids:
                raise ValueError(f"Duplicate series_id {series_id} at {index_path}:{line_number}")

            relative_path = Path(relative_feed)
            if relative_path.is_absolute():
                raise ValueError(f"Feed path must be relative at {index_path}:{line_number}")
            feed_path = (root / relative_path).resolve()
            try:
                feed_path.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"Feed path escapes STL_DATA_DIR at {index_path}:{line_number}") from exc
            seen_series_ids.add(series_id)
            feeds.append((series_id, feed_path))
    return feeds


def read_valid_game_keys(data_dir: Path) -> set[tuple[str, str, str]]:
    games_path = data_dir / "meta" / "games.csv"
    if not games_path.is_file():
        raise FileNotFoundError(f"Game metadata not found: {games_path}")

    valid_keys = set()
    with games_path.open(encoding="utf-8", newline="") as games_file:
        reader = csv.DictReader(games_file)
        required_columns = {"title", "series_id", "game_id", "session", "session_valid"}
        if reader.fieldnames is None or not required_columns.issubset(reader.fieldnames):
            raise ValueError(f"Game metadata is missing columns: {games_path}")

        for line_number, row in enumerate(reader, start=2):
            if ((row.get("title") or "").strip() != "lol"
                    or (row.get("session_valid") or "").strip().casefold() != "true"):
                continue
            key = tuple((row.get(column) or "").strip()
                        for column in ("series_id", "game_id", "session"))
            if not all(key):
                raise ValueError(f"Missing valid game key at {games_path}:{line_number}")
            valid_keys.add(key)
    return valid_keys


def read_team_series_ids(data_dir: Path, team_id: str) -> set[str]:
    games_path = data_dir / "meta" / "games.csv"
    if not games_path.is_file():
        raise FileNotFoundError(f"Game metadata not found: {games_path}")

    series_ids = set()
    with games_path.open(encoding="utf-8", newline="") as games_file:
        reader = csv.DictReader(games_file)
        required_columns = {"title", "series_id", "team1_id", "team2_id"}
        if reader.fieldnames is None or not required_columns.issubset(reader.fieldnames):
            raise ValueError(f"Game metadata is missing team columns: {games_path}")

        for line_number, row in enumerate(reader, start=2):
            if (row.get("title") or "").strip() != "lol":
                continue
            series_id = (row.get("series_id") or "").strip()
            if not series_id:
                raise ValueError(f"Missing series_id at {games_path}:{line_number}")
            team1_id = (row.get("team1_id") or "").strip()
            team2_id = (row.get("team2_id") or "").strip()
            if team_id in (team1_id, team2_id):
                series_ids.add(series_id)
    return series_ids


def iter_feed_events(feed_path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    try:
        import zstandard
    except ImportError as exc:
        raise RuntimeError("Reading GRID feeds requires zstandard; install requirements.txt") from exc

    session = 0
    session_active = False
    with zstandard.open(feed_path, "rt", encoding="utf-8") as feed:
        for line_number, line in enumerate(feed, start=1):
            if not line.strip():
                continue
            try:
                envelope = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {feed_path}:{line_number}") from exc
            if not isinstance(envelope, dict) or not isinstance(envelope.get("events"), list):
                raise ValueError(f"Invalid event envelope in {feed_path}:{line_number}")

            for event in envelope["events"]:
                if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                    raise ValueError(f"Invalid event in {feed_path}:{line_number}")
                event_type = event["type"]
                if event_type == "grid-started-feed":
                    if session_active:
                        raise ValueError(f"Nested feed session in {feed_path}:{line_number}")
                    session += 1
                    session_active = True
                elif not session_active:
                    raise ValueError(f"Event outside a feed session in {feed_path}:{line_number}")

                yield session, event

                if event_type == "grid-ended-feed":
                    session_active = False

    if session == 0:
        raise ValueError(f"No grid-started-feed event found in {feed_path}")
    if session_active:
        raise ValueError(f"Feed session did not end in {feed_path}")


@dataclass(frozen=True)
class Ban:
    series_id: str
    game_id: str
    session: str
    team_id: str
    champion_id: str
    champion: str


@dataclass(frozen=True)
class ImportResult:
    ban_count: int
    loaded_series: tuple[str, ...]
    skipped_series: tuple[tuple[str, str], ...]
    games_by_ban_count: tuple[tuple[int, int], ...] = ()
    unmatched_champions: tuple[str, ...] | None = ()


def _required_event_id(value: Any, label: str, context: str) -> str:
    if not isinstance(value, dict) or value.get("id") is None:
        raise ValueError(f"Missing {label} ID in {context}")
    identifier = str(value["id"]).strip()
    if not identifier:
        raise ValueError(f"Missing {label} ID in {context}")
    return identifier


def _event_game_id(event: dict[str, Any], context: str) -> str:
    delta = event.get("seriesStateDelta")
    games = delta.get("games") if isinstance(delta, dict) else None
    if not isinstance(games, list) or not games:
        raise ValueError(f"Missing game context in {context}")

    game_ids = set()
    for game in games:
        if not isinstance(game, dict) or game.get("id") is None:
            raise ValueError(f"Invalid game context in {context}")
        game_id = str(game["id"]).strip()
        if not game_id:
            raise ValueError(f"Invalid game context in {context}")
        game_ids.add(game_id)
    if len(game_ids) != 1:
        raise ValueError(f"Ambiguous game context in {context}")
    return game_ids.pop()


def replay_series_bans(
        series_id: str,
        events: Iterable[tuple[int, dict[str, Any]]],
        valid_game_keys: set[tuple[str, str, str]],
) -> list[Ban]:
    valid_sessions = {
        session for key_series_id, _, session in valid_game_keys if key_series_id == series_id
    }
    active_bans = {}
    pending_by_key = defaultdict(list)
    next_ban_id = 0

    for session_number, event in events:
        event_type = event.get("type")
        if event_type not in ("team-banned-character", "team-!banned-character"):
            continue

        session = str(session_number)
        if session not in valid_sessions:
            continue

        event_id = event.get("id", "<unknown>")
        context = f"series {series_id}, session {session}, event {event_id}"
        game_id = _event_game_id(event, context)
        if (series_id, game_id, session) not in valid_game_keys:
            continue

        team_id = _required_event_id(event.get("actor"), "team", context)
        champion_id = _required_event_id(event.get("target"), "champion", context)
        action_key = (session, game_id, team_id, champion_id)

        if event_type == "team-banned-character":
            target = event["target"]
            state = target.get("state")
            state_delta = target.get("stateDelta")
            champion = None
            for character_state in (state, state_delta):
                if isinstance(character_state, dict):
                    name = character_state.get("name")
                    if isinstance(name, str) and name.strip():
                        champion = name.strip()
                        break
            if champion is None:
                raise ValueError(f"Missing champion name in {context}")

            ban = Ban(series_id, game_id, session, team_id, champion_id, champion)
            active_bans[next_ban_id] = ban
            pending_by_key[action_key].append(next_ban_id)
            next_ban_id += 1
        else:
            pending = pending_by_key.get(action_key)
            if not pending:
                raise ValueError(f"Unmatched ban reversal in {context}")
            del active_bans[pending.pop()]

    return list(active_bans.values())


def _ensure_bans_table(connection: sqlite3.Connection) -> None:
    expected_columns = {
        "series_id": "TEXT",
        "game_id": "TEXT",
        "session": "TEXT",
        "team_id": "TEXT",
        "champion": "TEXT",
    }
    existing = connection.execute(
        "SELECT type FROM sqlite_master WHERE name = ? COLLATE NOCASE", ("bans",)
    ).fetchone()
    if existing is None:
        connection.execute("""CREATE TABLE bans (
            series_id TEXT, game_id TEXT, session TEXT,
            team_id TEXT, champion TEXT)""")
        return
    if existing[0] != "table":
        raise ValueError(f"Incompatible object named bans: {existing[0]}")

    columns = connection.execute("PRAGMA table_info(bans)").fetchall()
    actual_columns = {column[1].casefold(): column[2].strip().upper() for column in columns}
    if len(columns) != len(expected_columns) or actual_columns != expected_columns:
        raise ValueError(
            "Incompatible bans table schema; expected TEXT columns "
            "series_id, game_id, session, team_id, champion"
        )


def refresh_bans(
        data_dir: Path,
        database_path: Path | None = None,
        team_id: str | None = None,
) -> ImportResult:
    feeds = read_series_index(data_dir)
    valid_game_keys = read_valid_game_keys(data_dir)
    if team_id is not None:
        team_id = team_id.strip()
        if not team_id:
            raise ValueError("Team ID cannot be empty")
        team_series_ids = read_team_series_ids(data_dir, team_id)
        feeds = [(series_id, feed_path) for series_id, feed_path in feeds
                 if series_id in team_series_ids]
    if database_path is None:
        database_path = Path(__file__).resolve().parents[1] / "scoutdrill.db"

    connection = sqlite3.connect(database_path)
    try:
        connection.execute("BEGIN")
        _ensure_bans_table(connection)
        connection.commit()

        loaded_series = []
        skipped_series = []
        ban_count = 0
        loaded_champions = set()
        ban_counts_by_game = {}
        for series_id, feed_path in feeds:
            try:
                events = iter_feed_events(feed_path)
                try:
                    bans = replay_series_bans(series_id, events, valid_game_keys)
                finally:
                    events.close()

                connection.execute("BEGIN")
                connection.execute("DELETE FROM bans WHERE series_id = ?", (series_id,))
                connection.executemany(
                    """INSERT INTO bans (series_id, game_id, session, team_id, champion)
                       VALUES (?, ?, ?, ?, ?)""",
                    ((ban.series_id, ban.game_id, ban.session, ban.team_id, ban.champion)
                     for ban in bans),
                )
                connection.commit()
            except Exception as exc:
                if connection.in_transaction:
                    connection.rollback()
                skipped_series.append((series_id, f"{type(exc).__name__}: {exc}"))
                continue

            loaded_series.append(series_id)
            ban_count += len(bans)
            loaded_champions.update(ban.champion for ban in bans)
            for ban in bans:
                game_key = (ban.series_id, ban.game_id, ban.session)
                ban_counts_by_game[game_key] = ban_counts_by_game.get(game_key, 0) + 1

        loaded_series_ids = set(loaded_series)
        game_ban_counts = {
            game_key: ban_counts_by_game.get(game_key, 0)
            for game_key in valid_game_keys
            if game_key[0] in loaded_series_ids
        }
        games_by_ban_count = Counter(game_ban_counts.values())

        picks_table = connection.execute(
            "SELECT type FROM sqlite_master WHERE name = ? COLLATE NOCASE", ("picks",)
        ).fetchone()
        unmatched_champions = None
        if picks_table is not None and picks_table[0] == "table":
            picks_columns = {
                column[1].casefold() for column in connection.execute("PRAGMA table_info(picks)")
            }
            if "champion" in picks_columns:
                pick_champions = {
                    row[0] for row in connection.execute(
                        "SELECT DISTINCT champion FROM picks WHERE champion IS NOT NULL"
                    )
                }
                unmatched_champions = tuple(sorted(loaded_champions - pick_champions))

        return ImportResult(
            ban_count,
            tuple(loaded_series),
            tuple(skipped_series),
            tuple(sorted(games_by_ban_count.items())),
            unmatched_champions,
        )
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Load League bans into scoutdrill.db")
    parser.add_argument("--team", metavar="TEAM_ID", help="load series containing this team ID")
    args = parser.parse_args(argv)

    try:
        result = refresh_bans(get_data_dir(), team_id=args.team)
    except Exception as exc:
        print(f"Failed to refresh bans: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print("Bans:", result.ban_count)
    print(f"Loaded series ({len(result.loaded_series)}):")
    for series_id in result.loaded_series:
        print(f"  {series_id}")
    if not result.loaded_series:
        print("  (none)")
    print(f"Skipped series ({len(result.skipped_series)}):")
    for series_id, reason in result.skipped_series:
        print(f"  {series_id}: {reason}")
    if not result.skipped_series:
        print("  (none)")
    print("Games by ban count (successfully loaded valid games):")
    for ban_count, game_count in result.games_by_ban_count:
        print(f"  {ban_count} bans: {game_count} games")
    if not result.games_by_ban_count:
        print("  (none)")
    if result.unmatched_champions is None:
        print("Champion names missing from picks: unavailable (picks table or champion column missing)")
    elif result.unmatched_champions:
        print("Champion names missing from picks:")
        for champion in result.unmatched_champions:
            print(f"  {champion}")
    else:
        print("Champion names missing from picks: none")


if __name__ == "__main__":
    main()