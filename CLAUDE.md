# Portfolio Agent

A local web app that checks a stock portfolio against the owner's investment thesis. Claude gives each holding a verdict, and the app shows what changed since the last run. Indian markets: rupees (₹), NSE/BSE tickers.

## Hard rules
- **No personal data in the project.** No real holdings, thesis text, run history or database files belong in this folder or in code, fixtures or docs. Every profile starts from a blank form. All user data lives only in SQLite (`data/app.db`, created at runtime) and must never be committed or shipped.
- **Don't rewrite the check.** The hysteresis and cooldown logic in `agent/changes.py` and the price fetch in `agent/prices.py` were verified identical to the original scripts on 2026-12-21. Change them only deliberately, and re-test buffer and cooldown behaviour across a sequence of runs where prices hover around the thresholds.
- **The agent stays storage-free.** `agent/` never touches the database or the filesystem beyond its own config. Callers pass the previous run in and save the result, so a scheduled job can use it the same way the web app does.

## Layout
- `agent/`: the agent. Entry point `agent.run_check(thesis, style_rules, holdings, prev_run, asof=None)`.
  - `prices.py`: Yahoo daily candles (`.NS`, then `.BO`), with the price, day %, 52-week range and sources.
  - `check.py` and `prompt.md`: the Claude verdicts through the `claude` CLI. A missing or invalid answer is retried once, then marked REVIEW.
  - `changes.py`: builds the run and the "changed since last run" diff.
  - `thresholds.toml`: stretch, small position, buffer and cooldown. They apply to every profile.
- `app/`: the web app, standard library only. `server.py` (HTTP and HTML), `db.py` (SQLite: profiles, holdings, runs), `jobs.py` (runs a stored profile; the CLI for scheduled jobs), `templates/`, `static/`.

## Behaviour to preserve
- **Verdicts:** KEEP (shown as Hold), ADD, TRIM, SELL, REVIEW, WATCH. The definitions are in `agent/prompt.md`, and the profile's own thesis and style rules override them. With only price data, the check prefers KEEP or REVIEW over TRIM or SELL, and every reason cites the thesis.
- **Memory:** the previous run's verdicts go into the prompt. A verdict changes only when the data or a rule justifies it, and the reason says what changed.
- **Runs:** one per profile per price date, and a same-day re-run replaces it. The diff compares against the latest run with an earlier date. `--asof` and the date on Re-run use the last close on or before that date.
- **Changes list:** only verdict changes, new or removed holdings, and threshold crossings, after the buffer and cooldown. Everything else is deliberately not reported.
- **Sources on every card:** built only from the stock's `sources` data, never invented. Show the price page and raw API link with the price time; if there is no price page, say "price from Zerodha CSV LTP, not independently verified". Weight and gain are labelled as computed. Any claim about the business itself is general knowledge, not sourced.
- **Audit trail:** each run stores the 52-week range per stock, plus the exact prompt and Claude's raw replies (`run["claude"]`), shown under "What Claude saw and said".
- **The footer:** not financial advice.

## Running
- `./run_app.sh` serves http://localhost:8000 (set `PORT` to change). It needs the `claude` CLI installed and logged in.
- `python3 -m app.jobs <id>... | --all [--asof YYYY-MM-DD]` runs checks without the browser.
- `PORTFOLIO_DB=/path/to/test.db` points the app at another database. Use it for tests, never `data/app.db`.
- To test without calling Claude, pass `ask=` (a function from the prompt to a reply: text, or a verdict dict) to `run_check` or `run_profile`.

## TODO
- Move the thesis check from the `claude` CLI to the Anthropic API. Only `agent/check.py::_ask_claude` changes.
- Convert the thesis into rules, so verdicts stop flipping between runs with nothing changed (verdict changes bypass the hysteresis band). Open question: how, given the check only sees price data, so rules like "ROE under 15%" can't run, and pure price rules contradict "judge the business, not the price". Ideas: let code decide the mechanical verdicts (over 5x is REVIEW, under 1% is WATCH) using the hysteresis state; classify each stock against the thesis once at profile save and reuse it; confirm a verdict change on a second run. Measure the flip rate first (same data, several runs).
- Thesis builder: help the user build out their thesis (a guided interview in the app, as the original thesis was made), then help them convert it into quantitative rules as far as possible, so Claude has an easier, more consistent job evaluating each stock. Rules that can't be quantified stay as written guidance. Most useful rules (ROE, margins, growth, debt) need a fundamentals data source, which the app doesn't have yet. Overlaps with the item above: the rules it produces are what steady the verdicts.
