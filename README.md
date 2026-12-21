# Portfolio agent

## Web app
    ./run_app.sh            # http://localhost:8000  (PORT=9000 ./run_app.sh to change)

The page opens on your latest profile. Saving the form updates that profile and runs a check, so
"changed since last run" carries on. Use **New profile** for a separate portfolio with its own history.
Every profile starts from a blank form: type your holdings in, or load a Zerodha holdings CSV.
Data lives in `data/app.db` (SQLite).

On a profile's page:
- **Re-run check as of** a date runs the check on the last close on or before that date. Leave it empty for the latest prices.
- **Past runs** switches between saved runs.

## Scheduled job
    python3 -m app.jobs 1                      # re-run profile 1 with today's prices
    python3 -m app.jobs --all                  # every profile
    python3 -m app.jobs 1 --asof 2026-12-17    # as of an earlier date

## Layout
- `agent/`: the agent. It doesn't touch storage, so the web app and a scheduled job both call `agent.run_check(...)`.
  - `prices.py`: Yahoo prices (moved from prices.py).
  - `check.py` and `prompt.md`: the thesis check (Claude).
  - `changes.py`: hysteresis and cooldown diff (moved from compare.py).
- `app/`: the web app. `server.py` (stdlib), `db.py` (SQLite), `jobs.py` (run a stored profile).

Thresholds (stretch, small position, buffer, cooldown) are in `agent/thresholds.toml` and apply to every profile.
A re-run on the same price date replaces that day's run, so changes show from the next trading day.

## TODO
- [ ] Move the thesis check from the `claude` CLI to the Anthropic API. Only `agent/check.py::_ask_claude` changes.
- [ ] Convert the thesis into rules, so verdicts stay steady between runs. Details in CLAUDE.md.
- [ ] Thesis builder: help the user write their thesis, then turn it into quantitative rules where possible. Details in CLAUDE.md.

Verdicts: KEEP, ADD, TRIM, SELL, REVIEW and WATCH, defined in `agent/prompt.md`.
