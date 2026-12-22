"""One-off: copy profiles, holdings and run history from the old local SQLite file into Postgres (DATABASE_URL).

    DATABASE_URL=... python3 -m app.migrate_sqlite data/app.db

Each profile gets a new unguessable slug; the script prints the new /p/<slug> path for each.
Safe to run once. Running it again would create duplicate profiles.
"""
import json, sqlite3, sys
from . import db


def main(path):
    src = sqlite3.connect(path); src.row_factory = sqlite3.Row
    dst = db.connect()
    try:
        for p in src.execute("SELECT * FROM profiles ORDER BY id"):
            holdings = [dict(r) for r in src.execute("SELECT ticker, qty, buy_price FROM holdings WHERE profile_id = ? ORDER BY pos", (p["id"],))]
            pid, slug = db.save_profile(dst, None, p["name"], p["thesis"], p["style_rules"], holdings)
            runs = [json.loads(r["data"]) for r in src.execute("SELECT data FROM runs WHERE profile_id = ? ORDER BY date", (p["id"],))]
            for run in runs: db.save_run(dst, pid, run)
            print(f"{p['name']!r}: {len(holdings)} holdings, {len(runs)} run(s) -> /p/{slug}")
    finally:
        dst.close(); src.close()


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    main(sys.argv[1])
