import csv
import os
import sqlite3
from collections import Counter
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

if __package__:
    from . import auth as auth_module
    from . import habits as habits_module
    from . import freshness as freshness_module
    from . import quiz as quiz_module
else:
    import auth as auth_module
    import habits as habits_module
    import freshness as freshness_module
    import quiz as quiz_module

DB = habits_module.DB


@asynccontextmanager
async def lifespan(_app):
    auth_module.initialize_database(DB)
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    username: str
    password: str


class DemoLoginRequest(BaseModel):
    role: Literal["player", "coach"]


@app.post("/login")
def login(credentials: LoginRequest):
    try:
        user = auth_module.authenticate_user(DB, credentials.username, credentials.password)
        if not user:
            raise HTTPException(
                status_code=401,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token = auth_module.create_access_token(user)
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read users: {error}") from error
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": auth_module.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": auth_module.public_user(user),
    }


@app.post("/demo-login")
def demo_login(payload: DemoLoginRequest, request: Request):
    auth_module.require_local_demo(request)
    user = auth_module.demo_user(DB, payload.role)
    return {
        "access_token": auth_module.create_access_token(user),
        "token_type": "bearer",
        "expires_in": auth_module.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": auth_module.public_user(user),
    }


@app.get("/me")
def me(user=Depends(auth_module.get_current_user)):
    return auth_module.public_user(user)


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
def teams(user=Depends(auth_module.get_current_user)):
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
def matchup(team_id: str, user=Depends(auth_module.get_current_user)):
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


@app.get("/quiz")
def quiz(team_id: str, user=Depends(auth_module.require_role("player"))):
    if team_id not in read_team_ids():
        raise HTTPException(status_code=404, detail=f"Unknown team: {team_id}")
    try:
        habits = freshness_module.freshness(team_id)
        team_name = read_team_names().get(team_id) or f"team {team_id}"
        return {"team_id": team_id, "questions": quiz_module.build_questions(habits, team_name)}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read quiz data: {error}") from error


class AnswerSubmission(BaseModel):
    team_id: str
    champion: str
    choice: Literal["Still picks", "Picks less", "Stopped"]
    confidence: Literal["sure", "guessing"]


@app.post("/answers")
def submit_answer(submission: AnswerSubmission, user=Depends(auth_module.require_role("player"))):
    if submission.team_id not in read_team_ids():
        raise HTTPException(status_code=404, detail=f"Unknown team: {submission.team_id}")
    try:
        habit = quiz_module.find_habit(
            freshness_module.freshness(submission.team_id), submission.champion,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read quiz data: {error}") from error

    correct = submission.choice == quiz_module.EXPECTED[habit[5]]
    try:
        answer_id = quiz_module.save_answer(
            DB, user["user_id"], submission.team_id, user["display_name"],
            submission.champion, submission.choice, submission.confidence, correct, habit,
        )
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not save answer: {error}") from error
    return {
        "answer_id": answer_id,
        "result": "right" if correct else "wrong",
        "old_count": habit[1],
        "old_total": habit[2],
        "new_count": habit[3],
        "new_total": habit[4],
        "old_series": habit[6],
        "new_series": habit[7],
    }


@app.get("/results")
def results(user=Depends(auth_module.get_current_user)):
    try:
        user_id = user["user_id"] if user["role"] == "player" else None
        return quiz_module.read_results(DB, user_id=user_id)
    except sqlite3.Error as error:
        raise HTTPException(status_code=500, detail=f"Could not read quiz results: {error}") from error