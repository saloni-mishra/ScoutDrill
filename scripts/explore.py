import csv
from pathlib import Path

DATA_DIR = Path(r"D:\data\meta")

with (DATA_DIR / "games.csv").open(encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))

lol = [g for g in rows if g["title"] == "lol"]
valid = [g for g in lol if g["session_valid"] == "True"]

# Runs only when you run this file, not when you import it
if __name__ == "__main__":
    print("Valid LoL games:", len(valid))