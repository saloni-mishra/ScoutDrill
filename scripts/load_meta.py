import csv
import sqlite3

from explore import valid, DATA_DIR

db = sqlite3.connect("scoutdrill.db")

# Create the two tables the first time only
db.execute("""CREATE TABLE IF NOT EXISTS games (
    series_id TEXT, game_id TEXT, session TEXT,
    started_at TEXT, patch TEXT, team1_id TEXT, team2_id TEXT)""")
db.execute("""CREATE TABLE IF NOT EXISTS picks (
    series_id TEXT, game_id TEXT, session TEXT,
    team_id TEXT, player_id TEXT, player_name TEXT, champion TEXT)""")

# Empty them, so running again doesn't duplicate rows
db.execute("DELETE FROM games")
db.execute("DELETE FROM picks")

for g in valid:
    db.execute("INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?)",
               (g["series_id"], g["game_id"], g["session"], g["started_at"],
                g["patch"], g["team1_id"], g["team2_id"]))

# One key per valid game, to pick the matching roster rows
valid_keys = {(g["series_id"], g["game_id"], g["session"]) for g in valid}

with (DATA_DIR / "rosters.csv").open(encoding="utf-8", newline="") as f:
    for r in csv.DictReader(f):
        key = (r["series_id"], r["game_id"], r["session"])
        if (key in valid_keys
                and r["title"] == "lol"
                and r["participation_status"] == "active"
                and r["character_name"] != ""):
            db.execute("INSERT INTO picks VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (r["series_id"], r["game_id"], r["session"], r["team_id"],
                        r["player_id"], r["player_name"], r["character_name"]))

db.commit()
print("Games:", db.execute("SELECT COUNT(*) FROM games").fetchone()[0])
print("Picks:", db.execute("SELECT COUNT(*) FROM picks").fetchone()[0])
db.close()