import csv
import os
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

if __package__:
    from . import habits as habits_module
    from . import freshness as freshness_module
else:
    import habits as habits_module
    import freshness as freshness_module

DB = habits_module.DB
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def read_team_names():
    data_dir = os.environ.get("STL_DATA_DIR")
    if not data_dir:
        raise HTTPException(status_code=500, detail="STL_DATA_DIR is not set")

    games_path = Path(data_dir) / "meta" / "games.csv"
    if not games_path.is_file():
        raise HTTPException(status_code=500, detail=f"League games CSV not found: {games_path}")

    names = {}
    required = {"title", "started_at", "team1_id", "team1_name", "team2_id", "team2_name"}
    try:
        with games_path.open(encoding="utf-8-sig", newline="") as games_file:
            reader = csv.DictReader(games_file)
            if not required.issubset(reader.fieldnames or ()):
                raise HTTPException(status_code=500, detail="League games CSV is missing required columns")
            for row in reader:
                if row["title"] != "lol":
                    continue
                for id_column, name_column in (("team1_id", "team1_name"), ("team2_id", "team2_name")):
                    team_id = (row[id_column] or "").strip()
                    name = (row[name_column] or "").strip()
                    if not team_id or not name:
                        continue
                    key = (row["started_at"] or "", name)
                    if team_id not in names or key > names[team_id][0]:
                        names[team_id] = (key, name)
    except (OSError, UnicodeError, csv.Error) as error:
        raise HTTPException(status_code=500, detail=f"Could not read League games CSV: {error}") from error
    return {team_id: value[1] for team_id, value in names.items()}


def read_team_ids():
    if not Path(DB).is_file():
        raise HTTPException(status_code=500, detail=f"Database not found: {DB}")
    try:
        with closing(sqlite3.connect(DB)) as connection:
            return [row[0] for row in connection.execute(
                "SELECT DISTINCT CAST(team_id AS TEXT) FROM picks "
                "WHERE team_id IS NOT NULL AND TRIM(CAST(team_id AS TEXT)) != '' "
                "ORDER BY CAST(team_id AS TEXT)"
            )]
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read picks table: {error}") from error


@app.get("/teams")
def teams():
    names = read_team_names()
    return [{"team_id": team_id, "name": names.get(team_id)} for team_id in read_team_ids()]


def all_team_counts(date_range):
    if date_range is None:
        return Counter(), 0

    try:
        with closing(sqlite3.connect(DB)) as connection:
            rows = connection.execute("""
                WITH series_dates AS (
                    SELECT series_id, MIN(date(started_at)) AS start_date
                    FROM games
                    GROUP BY series_id
                ), participants AS (
                    SELECT series_id, team_id
                    FROM (
                        SELECT series_id, team1_id AS team_id FROM games
                        UNION
                        SELECT series_id, team2_id AS team_id FROM games
                    )
                    WHERE team_id IS NOT NULL AND TRIM(CAST(team_id AS TEXT)) != ''
                ), window_participants AS (
                    SELECT DISTINCT p.series_id, p.team_id
                    FROM participants p
                    JOIN series_dates d ON d.series_id = p.series_id
                    WHERE d.start_date BETWEEN ? AND ?
                )
                SELECT wp.series_id, wp.team_id, p.champion
                FROM window_participants wp
                LEFT JOIN (
                    SELECT DISTINCT series_id, team_id, champion
                    FROM picks
                    WHERE champion IS NOT NULL
                ) p ON p.series_id = wp.series_id AND p.team_id = wp.team_id
            """, date_range).fetchall()
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read all-team matchup data: {error}") from error

    participants = set()
    champion_picks = set()
    for series_id, team_id, champion in rows:
        participants.add((series_id, team_id))
        if champion is not None:
            champion_picks.add((champion, series_id, team_id))
    return Counter(champion for champion, _, _ in champion_picks), len(participants)


@app.get("/matchup")
def matchup(team_id: str):
    if team_id not in read_team_ids():
        raise HTTPException(status_code=404, detail=f"Unknown team: {team_id}")
    habits = freshness_module.freshness(team_id)
    if not habits:
        return []
    try:
        old_dates, new_dates = habits_module.series_date_ranges(team_id, DB)
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read matchup windows: {error}") from error
    all_old_count, all_old_total = all_team_counts(old_dates)
    all_new_count, all_new_total = all_team_counts(new_dates)
    return [
        {
            "champion": champion,
            "old_count": old_count,
            "old_total": old_total,
            "new_count": new_count,
            "new_total": new_total,
            "all_old_count": all_old_count.get(champion, 0),
            "all_old_total": all_old_total,
            "all_new_count": all_new_count.get(champion, 0),
            "all_new_total": all_new_total,
            "status": status,
            "old_series": old_series,
            "new_series": new_series,
        }
        for champion, old_count, old_total, new_count, new_total,
        status, old_series, new_series in habits
    ]