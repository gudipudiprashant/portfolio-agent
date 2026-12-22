# Portfolio agent

A web app that checks a stock portfolio against your own investment thesis. Claude (Haiku 5.5 by default) gives each holding a verdict (Hold, Add, Trim, Sell, Review, Watch) with a reason, and the page shows what changed since the last run.

Python standard-library HTTP server · Postgres (Neon) via psycopg · Anthropic Messages API over urllib · Yahoo prices · deployed on Render's free tier · daily run from GitHub Actions.

## Deploy

1. **Neon:** create a project and copy its connection string (it ends in `?sslmode=require`). Tables are created on first start.
2. **Anthropic:** create an API key in the Claude Console for this deployment.
3. **Render:** New → Blueprint, pick this repo. `render.yaml` creates a free web service and asks for:
   - `DATABASE_URL`: the Neon connection string
   - `ANTHROPIC_API_KEY`
   - `RUN_SECRET`: a long random string, e.g. `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`
4. **GitHub:** Settings → Secrets and variables → Actions, add `APP_URL` (your `https://….onrender.com`) and the same `RUN_SECRET`. `.github/workflows/run-daily.yml` then calls `POST /run-daily` at 23:30 UTC (05:00 IST) every day. Run it once by hand from the Actions tab to check it.
5. **Optional, to move existing local data:** `DATABASE_URL=… .venv/bin/python -m app.migrate_sqlite data/app.db` prints the new private URL of each profile.

## Run locally

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    export DATABASE_URL=…          # e.g. a Neon dev branch
    export ANTHROPIC_API_KEY=…
    ./run_app.sh                   # http://localhost:8000

## How it behaves

- Each profile lives at a private, unguessable `/p/<slug>` URL. A cookie sends you back to your own profile, and nothing lists other people's.
- Saving the form updates that profile and runs a check. **Re-run check** takes an optional "as of" date.
- Each profile gets at most `CHECKS_PER_PROFILE` checks a day (default 10, the daily run included), and the whole app at most `CHECKS_PER_DAY` (default 50) as a backstop, since anyone can create a profile. Days reset at midnight India time.
- Each run stores prices, the 52-week range, verdicts, reasons, the exact prompt, Claude's raw reply and its token cost.

## Command line

    .venv/bin/python -m app.jobs --all                     # re-check every profile
    .venv/bin/python -m app.jobs <slug> --asof 2026-12-17  # one profile, as of a past date

## Layout

- `agent/`: the check, with no storage. `prices.py` (Yahoo), `check.py` and `prompt.md` (Claude), `changes.py` (hysteresis diff), `thresholds.toml`.
- `app/`: `server.py` (HTTP), `db.py` (Postgres), `jobs.py` (runs stored profiles), `migrate_sqlite.py` (one-off import), `templates/`, `static/`.
- Deploy: `render.yaml`, `requirements.txt`, `.python-version`, `.github/workflows/run-daily.yml`.

## TODO
- [ ] Convert the thesis into rules, so verdicts stay steady between runs. Details in CLAUDE.md.
- [ ] Thesis builder: help the user write their thesis, then turn it into quantitative rules where possible. Details in CLAUDE.md.
