import sqlite3
from collections import Counter
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "scoutdrill.db"


def _team_history(team_id, db_path):
    db = sqlite3.connect(db_path)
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
    return start, champs


def _series_windows(start):
    order = sorted(start, key=start.get)                    # oldest first
    return order[-28:-8], order[-8:]


def series_date_ranges(team_id, db_path=None):
    start, _ = _team_history(team_id, DB if db_path is None else db_path)
    older, recent = _series_windows(start)

    def date_range(series):
        if not series:
            return None
        return str(start[series[0]])[:10], str(start[series[-1]])[:10]

    return date_range(older), date_range(recent)


def habits_with_series(team_id):
    start, champs = _team_history(team_id, DB)
    older, recent = _series_windows(start)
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