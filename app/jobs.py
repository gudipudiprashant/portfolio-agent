"""Run the agent for a stored profile and save the result. Used by the web app, and by a scheduled job:

    python3 -m app.jobs 1                       # run profile 1 with the latest prices
    python3 -m app.jobs --all                   # run every profile
    python3 -m app.jobs 1 --asof 2026-12-17     # run as of an earlier date (last close on or before it)
"""
import argparse, datetime as dt, sys
from agent import run_check
from . import db


def run_profile(pid, asof=None, ask=None):
    """asof: a datetime.date, or None for the latest prices."""
    c = db.connect()
    try:
        p = db.get_profile(c, pid)
        if not p: raise ValueError(f"No profile {pid}")
        if asof and asof > dt.date.today(): raise ValueError(f"{asof} is in the future")
        holdings = [dict(ticker=h["ticker"], shares=h["qty"], cost=h["buy_price"]) for h in p["holdings"]]
        run = run_check(p["thesis"], p["style_rules"], holdings, prev_run=lambda d: db.run_before(c, pid, d), asof=asof, ask=ask)
        db.save_run(c, pid, run)
        return run
    finally:
        c.close()


def main(argv):
    ap = argparse.ArgumentParser(prog="python3 -m app.jobs")
    ap.add_argument("ids", nargs="*", type=int, help="profile ids")
    ap.add_argument("--all", action="store_true", help="run every profile")
    ap.add_argument("--asof", type=dt.date.fromisoformat, help="YYYY-MM-DD: use the last close on or before this date")
    a = ap.parse_args(argv)
    c = db.connect()
    ids = [p["id"] for p in db.list_profiles(c)] if a.all else a.ids
    c.close()
    if not ids: ap.error("give profile ids or --all")
    for pid in ids:
        run = run_profile(pid, a.asof)
        print(f"profile {pid}: {run['date']} run {run['run_no']}, {len(run['changes'])} change(s)" + "".join(f"\n  {x['ticker']}: {'; '.join(x['why'])}" for x in run["changes"]))


if __name__ == "__main__":
    main(sys.argv[1:])
