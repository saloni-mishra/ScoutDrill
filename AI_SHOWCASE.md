# AI Showcase

## 2 Jan 2027: Loading League bans with Junie

### What I was building
`scripts/load_bans.py`, which reads match files and saves each team ban
into `scoutdrill.db`.

### My first prompt
```text
Read AGENTS.md. Create scripts/load_bans.py that reads League match files
from the folder in STL_DATA_DIR and adds bans to scoutdrill.db. Remove bans
undone by a `!` event. First show me your plan, then wait for my OK.
```

### Junie's plan (summary)
- Read the data folder from STL_DATA_DIR
- Keep only valid games, like load_meta.py
- Stream the compressed match files line by line
- Remove bans that a later `!` event undoes
- Refresh the bans table in one transaction
- Test with made-up data, so no match data enters the repository

### What I changed
I reviewed the work and used  another AI assistant for in-depth knowledge. Loading everything
in one transaction meant one bad file could cancel the whole load. I sent:
```text
load_bans.py needs these changes:
1. Commit one series at a time. If a series fails, keep its old
   bans, skip it, and list it at the end. A missing feed file
   must not stop the whole run.
2. Add a --team option that loads only that team ID's series.
3. Print series loaded and skipped, how many games have each
   ban count, and champion names that don't match the picks table.
```

### What went wrong
`zstandard` would not install on my MinGW Python, so the first run loaded
0 bans and skipped all 745 series. I moved to Python 3.14 using uv.

### Result
- 898 LYON bans from 36 of 37 series
- 89 games with 10 bans, 1 game with 8
- No champion names missing from picks
- Series 2885357 skipped: its file starts without a "feed started" event

### What I learned
One failing file should not stop a whole import, and a run that finishes
is not always a run that worked: I had to read the summary.