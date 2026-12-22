"""Run the agent for stored profiles and save the results. Used by the web app, POST /run-daily, and the CLI:

    python3 -m app.jobs --all                         # run every profile with the latest prices
    python3 -m app.jobs <slug> [<slug>...]            # run the profiles at /p/<slug>
    python3 -m app.jobs <slug> --asof 2026-12-17      # as of an earlier date (last close on or before it)
"""
import argparse, datetime as dt, sys, traceback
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


def run_all(skip=lambda pid: False, ask=None, log=print):
    """Runs every profile one after another; one failure doesn't stop the rest. Returns (ok, failed) counts."""
    c = db.connect()
    try: ids = db.all_profile_ids(c)
    finally: c.close()
    ok = failed = 0
    for pid in ids:
        if skip(pid): continue
        try:
            run = run_profile(pid, ask=ask); ok += 1
            log(f"profile {pid}: {run['date']} run {run['run_no']}, {len(run['changes'])} change(s)")
        except Exception:
            failed += 1; log(f"profile {pid}: failed\n{traceback.format_exc()}")
    return ok, failed


def main(argv):
    ap = argparse.ArgumentParser(prog="python3 -m app.jobs")
    ap.add_argument("slugs", nargs="*", help="profile slugs, as in /p/<slug>")
    ap.add_argument("--all", action="store_true", help="run every profile")
    ap.add_argument("--asof", type=dt.date.fromisoformat, help="YYYY-MM-DD: use the last close on or before this date")
    a = ap.parse_args(argv)
    if a.all:
        if a.asof: ap.error("--asof works with slugs, not --all")
        ok, failed = run_all(); sys.exit(1 if failed else 0)
    if not a.slugs: ap.error("give profile slugs or --all")
    c = db.connect()
    try: profiles = [(s, db.get_profile_by_slug(c, s)) for s in a.slugs]
    finally: c.close()
    for slug, p in profiles:
        if not p: sys.exit(f"no profile {slug}")
        run = run_profile(p["id"], a.asof)
        print(f"{slug}: {run['date']} run {run['run_no']}, {len(run['changes'])} change(s)" + "".join(f"\n  {x['ticker']}: {'; '.join(x['why'])}" for x in run["changes"]))


if __name__ == "__main__":
    main(sys.argv[1:])
