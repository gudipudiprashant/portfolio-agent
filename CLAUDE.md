# Portfolio Agent

A web app (deployed on Render's free tier, Postgres on Neon) that checks a stock portfolio against the owner's investment thesis. Claude (Haiku 5.5 by default) gives each holding a verdict, and the app shows what changed since the last run. Indian markets: rupees (₹), NSE/BSE tickers.

## Hard rules
- **No personal data in the project.** No real holdings, thesis text, run history or database files belong in this folder or in code, fixtures or docs. Every profile starts from a blank form. All user data lives only in Postgres (`DATABASE_URL`) and must never be committed. Secrets (`DATABASE_URL`, `ANTHROPIC_API_KEY`, `RUN_SECRET`) live only in Render and GitHub secrets, never in the repo.
- **Profiles are private by URL.** They're addressed only by an unguessable slug (`/p/<slug>`). Never list profiles, expose numeric ids, or redirect a visitor to anyone else's profile. The `profile` cookie only remembers the visitor's own.
- **Spend is capped.** Every check (web or `/run-daily`) goes through `db.take_check_quota`: `CHECKS_PER_PROFILE` (default 10) per profile per India-time day, plus a `CHECKS_PER_DAY` (default 50) backstop across all profiles. Keep it that way for any new path that calls Claude.
- **Don't rewrite the check.** The hysteresis and cooldown logic in `agent/changes.py` and the price fetch in `agent/prices.py` were verified identical to the original scripts on 2026-12-21; since then, one deliberate change on 2026-12-22: `prices._close_from_quote` fills an empty latest close from Yahoo's quote once the session is over. Change them only deliberately, and re-test buffer and cooldown behaviour across a sequence of runs where prices hover around the thresholds.
- **The agent stays storage-free.** `agent/` never touches the database or the filesystem beyond its own config (its only network calls are Yahoo and the Claude API). Callers pass the previous run in and save the result, so a scheduled job can use it the same way the web app does.

## Layout
- `agent/`: the agent. Entry point `agent.run_check(thesis, style_rules, holdings, prev_run, asof=None)`.
  - `prices.py`: Yahoo daily candles (`.NS`, then `.BO`), with the price, day %, 52-week range and sources.
  - `check.py` and `prompt.md`: the Claude verdicts on the Messages API via `urllib` (no SDK), `anthropic-version: 2026-10-21`. Model from `CLAUDE_MODEL` (default `claude-haiku-5-5`; Sonnet 5.6 and Opus 5.6 are priced in `PRICES` to compare), effort from `CLAUDE_EFFORT` (default `medium`). No temperature or prefill (both 400). On Sonnet and Opus it sends `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`), so a safety refusal is retried on the recommended model; a refusal that stands raises. Retries 429/5xx/529 with backoff. A missing or invalid answer is asked once more, then marked REVIEW. Token usage is saved with the run.
  - `changes.py`: builds the run and the "changed since last run" diff.
  - `thresholds.toml`: stretch, small position, buffer and cooldown. They apply to every profile.
- `app/`: the web app. `server.py` (standard-library HTTP and HTML; binds `HOST`, default 0.0.0.0, on `PORT`), `db.py` (Postgres via psycopg: profiles, holdings, runs as JSONB, a daily usage counter), `jobs.py` (runs stored profiles; the CLI), `migrate_sqlite.py` (one-off import of the old local SQLite file), `templates/`, `static/`.
- Deploy: `render.yaml` (Blueprint, free plan, `/healthz`), `requirements.txt`, `.python-version`, `.github/workflows/run-daily.yml` (cron `30 23 * * *` curls `POST /run-daily` with header `X-Run-Secret`).

## Behaviour to preserve
- **Verdicts:** KEEP (shown as Hold), ADD, TRIM, SELL, REVIEW, WATCH. The definitions are in `agent/prompt.md`, and the profile's own thesis and style rules override them. With only price data, the check prefers KEEP or REVIEW over TRIM or SELL, and every reason cites the thesis.
- **Memory:** the previous run's verdicts go into the prompt. A verdict changes only when the data or a rule justifies it, and the reason says what changed.
- **Runs:** one per profile per price date, and a same-day re-run replaces it. The diff compares against the latest run with an earlier date. `--asof` and the date on Re-run use the last close on or before that date.
- **Changes list:** only verdict changes, new or removed holdings, and threshold crossings, after the buffer and cooldown. Everything else is deliberately not reported.
- **Sources on every card:** built only from the stock's `sources` data, never invented. Show the price page and raw API link with the price time; if there is no price page, say "price from Zerodha CSV LTP, not independently verified". Weight and gain are labelled as computed. Any claim about the business itself is general knowledge, not sourced.
- **Audit trail:** each run stores the 52-week range per stock, plus the exact prompt and Claude's raw replies (`run["claude"]`), shown under "What Claude saw and said".
- **Disclaimer:** "Holdings and theses are sent to an AI model; this checks your own thesis and is not investment advice." shown above the submit button and in the footer (`DISCLAIMER` in `server.py`).

## Running
- Local: `.venv/bin/pip install -r requirements.txt`, set `DATABASE_URL` and `ANTHROPIC_API_KEY`, then `./run_app.sh` (binds 127.0.0.1).
- `python -m app.jobs --all` or `python -m app.jobs <slug> [--asof YYYY-MM-DD]` runs checks without the browser.
- Test against a throwaway Postgres or Neon branch, never production. Set `ANTHROPIC_BASE_URL` to point the client at a local fake API.
- To test without calling Claude, pass `ask=` (a function from the prompt to a reply: text, or a verdict dict) to `run_check` or `run_profile`.

## TODO
- Convert the thesis into rules, so verdicts stop flipping between runs with nothing changed (verdict changes bypass the hysteresis band). Open question: how, given the check only sees price data, so rules like "ROE under 15%" can't run, and pure price rules contradict "judge the business, not the price". Ideas: let code decide the mechanical verdicts (over 5x is REVIEW, under 1% is WATCH) using the hysteresis state; classify each stock against the thesis once at profile save and reuse it; confirm a verdict change on a second run. Measure the flip rate first (same data, several runs).
- Thesis builder: help the user build out their thesis (a guided interview in the app, as the original thesis was made), then help them convert it into quantitative rules as far as possible, so Claude has an easier, more consistent job evaluating each stock. Rules that can't be quantified stay as written guidance. Most useful rules (ROE, margins, growth, debt) need a fundamentals data source, which the app doesn't have yet. Overlaps with the item above: the rules it produces are what steady the verdicts.
