"""Portfolio agent: prices -> thesis check -> run with hysteresis diff.
Storage-agnostic: callers (the web app, a scheduled job) pass the previous run in and save the result.

    from agent import run_check
    run = run_check(thesis, style_rules, holdings, prev_run)
"""
from .changes import build_current, diff, load_thresholds
from .check import judge, VERDICTS
from .prices import fetch_prices


def run_check(thesis, style_rules, holdings, prev_run=None, asof=None, thresholds=None, ask=None):
    """holdings: [{ticker, shares, cost, ltp?, day_chg?}]; prev_run: the last run dict with an earlier date, None,
    or a function taking the price date and returning that run.
    Returns a run dict: date, prev_date, run_no, thresholds, holdings, state, suppressed, changes, unpriced,
    claude (the prompt and Claude's raw replies)."""
    th = thresholds or load_thresholds()
    prices, unpriced = fetch_prices(holdings, asof)
    if not prices:
        raise ValueError("No prices found for any holding. Check the tickers (NSE symbols, e.g. INFY).")
    date = max(p["sources"]["price_date"] for p in prices)
    if callable(prev_run): prev_run = prev_run(date)  # e.g. lambda d: latest stored run before d
    prev_verdicts = {t: dict(verdict=h["verdict"], reason=h["reason"]) for t, h in prev_run["holdings"].items()} if prev_run else {}
    verdicts, transcript = judge(thesis, style_rules, prices, prev_verdicts, th, **({"ask": ask} if ask else {}))
    cur = build_current(prices, verdicts)
    run_no, state, changes, suppressed = diff(prev_run, cur, th)
    return dict(date=date, prev_date=prev_run and prev_run["date"], run_no=run_no, thresholds=th, holdings=cur, state=state, suppressed=suppressed,
                changes=[dict(ticker=t, verdict=c["verdict"], why=why) for t, c, why in changes], unpriced=unpriced,
                claude=transcript)
