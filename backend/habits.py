import sqlite3
from collections import Counter
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "scoutdrill.db"

def habits_with_series(team_id):
    db = sqlite3.connect(DB)
    rows = db.execute("""
        SELECT p.series_id, p.champion, g.started_at
        FROM picks p
        JOIN games g ON g.series_id = p.series_id
          AND g.game_id = p.game_id AND g.session = p.session
        WHERE p.team_id = ?""", (team_id,)).fetchall()
    db.close()

    start, champs = {}, {}
    for series_id, champion, started_at in rows:
        start[series_id] = min(started_at, start.get(series_id, started_at))
        champs.setdefault(series_id, set()).add(champion)   # a set counts once

    order = sorted(start, key=start.get)                    # oldest first
    older, recent = order[-28:-8], order[-8:]
    old_count = Counter(c for s in older for c in champs[s])
    new_count = Counter(c for s in recent for c in champs[s])

    return [(c, n, len(older), new_count[c], len(recent),
             [s for s in older if c in champs[s]],
             [s for s in recent if c in champs[s]])
            for c, n in old_count.most_common()
            if n / len(older) >= 0.30]                      # a habit: 30% or more


def habits(team_id):
    return [row[:5] for row in habits_with_series(team_id)]


if __name__ == "__main__":
    for c, old, old_total, new, new_total in habits("54198"):
        print(f"{c}: {old}/{old_total} -> {new}/{new_total}")