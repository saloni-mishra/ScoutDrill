import json
import random
import sqlite3
from contextlib import closing


CHOICES = ("Still picks", "Picks less", "Stopped")
EXPECTED = {
    "Still true": "Still picks",
    "Fading": "Picks less",
    "Expired": "Stopped",
}


def build_questions(habits, team_name):
    eligible = list({row[0]: row for row in habits if row[5] in EXPECTED}.values())
    if len(eligible) < 8:
        raise ValueError("At least eight eligible habits are required")

    selected = []
    for status in EXPECTED:
        group = [row for row in eligible if row[5] == status]
        if group:
            selected.append(random.choice(group))
    remaining = [row for row in eligible if row not in selected]
    selected.extend(random.sample(remaining, 8 - len(selected)))
    random.shuffle(selected)
    return [{
        "champion": row[0],
        "prompt": f"Does {team_name} still pick {row[0]}?",
        "choices": CHOICES,
    } for row in selected]


def find_habit(habits, champion):
    for row in habits:
        if row[0] == champion and row[5] in EXPECTED:
            return row
    raise ValueError("Champion is not an eligible quiz question")


def save_answer(db_path, user_id, team_id, player_name, champion, choice, confidence, correct, habit):
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS answers (
                answer_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(user_id),
                team_id TEXT NOT NULL,
                player_name TEXT NOT NULL,
                champion TEXT NOT NULL,
                choice TEXT NOT NULL,
                confidence TEXT NOT NULL,
                is_correct INTEGER NOT NULL,
                old_count INTEGER NOT NULL,
                old_total INTEGER NOT NULL,
                new_count INTEGER NOT NULL,
                new_total INTEGER NOT NULL,
                old_series TEXT NOT NULL,
                new_series TEXT NOT NULL,
                answered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")
            cursor = connection.execute("""INSERT INTO answers (
                user_id, team_id, player_name, champion, choice, confidence, is_correct,
                old_count, old_total, new_count, new_total, old_series, new_series
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                user_id, team_id, player_name, champion, choice, confidence, int(correct),
                habit[1], habit[2], habit[3], habit[4],
                json.dumps(habit[6]), json.dumps(habit[7]),
            ))
            return cursor.lastrowid


def read_results(db_path, user_id=None):
    with closing(sqlite3.connect(db_path)) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'answers'"
        ).fetchone()
        if not exists:
            return []
        sql = """SELECT answer_id, user_id, team_id, player_name,
            champion, choice, confidence, is_correct, old_count, old_total,
            new_count, new_total, old_series, new_series, answered_at
            FROM answers
        """
        parameters = ()
        if user_id is not None:
            sql += " WHERE user_id = ?"
            parameters = (user_id,)
        sql += " ORDER BY CASE WHEN confidence = 'sure' AND is_correct = 0 THEN 0 ELSE 1 END, answer_id"
        rows = connection.execute(sql, parameters).fetchall()
    return [{
        "answer_id": answer_id,
        "user_id": answer_user_id,
        "team_id": team_id,
        "player_name": player_name,
        "champion": champion,
        "choice": choice,
        "confidence": confidence,
        "result": "right" if is_correct else "wrong",
        "old_count": old_count,
        "old_total": old_total,
        "new_count": new_count,
        "new_total": new_total,
        "old_series": json.loads(old_series),
        "new_series": json.loads(new_series),
        "answered_at": answered_at,
    } for (answer_id, answer_user_id, team_id, player_name, champion, choice, confidence, is_correct,
           old_count, old_total, new_count, new_total, old_series, new_series, answered_at) in rows]