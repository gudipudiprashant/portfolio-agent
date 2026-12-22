"""Postgres storage (Neon in production): profiles (theses), holdings, and date-wise run history.
Each run is one JSONB snapshot per profile per price date: prices, 52-week range, verdicts, reasons,
hysteresis state and the Claude transcript. Connection string from DATABASE_URL."""
import os, secrets
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
  id BIGSERIAL PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,              -- unguessable, used in URLs instead of the id
  name TEXT NOT NULL, thesis TEXT NOT NULL, style_rules TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS holdings (
  profile_id BIGINT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE, pos INTEGER NOT NULL,
  ticker TEXT NOT NULL, qty DOUBLE PRECISION NOT NULL, buy_price DOUBLE PRECISION NOT NULL,
  PRIMARY KEY (profile_id, ticker));
CREATE TABLE IF NOT EXISTS runs (
  id BIGSERIAL PRIMARY KEY,
  profile_id BIGINT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  date DATE NOT NULL, run_no INTEGER NOT NULL, data JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (profile_id, date));
CREATE TABLE IF NOT EXISTS check_usage (           -- checks per profile per India-time day, for the spend caps
  profile_id BIGINT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  day DATE NOT NULL, checks INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (profile_id, day));
"""
_ready = False


def connect():
    """A new autocommit connection; the schema is created on first use."""
    global _ready
    url = os.environ.get("DATABASE_URL")
    if not url: raise RuntimeError("DATABASE_URL is not set")
    c = psycopg.connect(url, row_factory=dict_row, autocommit=True)
    if not _ready:
        c.execute(SCHEMA); _ready = True
    return c


def _profile_with_holdings(c, p):
    if not p: return None
    p = dict(p)
    p["holdings"] = list(c.execute("SELECT ticker, qty, buy_price FROM holdings WHERE profile_id = %s ORDER BY pos", (p["id"],)))
    return p


def get_profile(c, pid):
    return _profile_with_holdings(c, c.execute("SELECT * FROM profiles WHERE id = %s", (pid,)).fetchone())


def get_profile_by_slug(c, slug):
    return _profile_with_holdings(c, c.execute("SELECT * FROM profiles WHERE slug = %s", (slug,)).fetchone())


def all_profile_ids(c):
    return [r["id"] for r in c.execute("SELECT id FROM profiles ORDER BY id")]


def save_profile(c, pid, name, thesis, style_rules, holdings):
    """Create (pid=None) or update a profile and replace its holdings. Returns (id, slug)."""
    with c.transaction():
        if pid is None:
            r = c.execute("INSERT INTO profiles (slug, name, thesis, style_rules) VALUES (%s, %s, %s, %s) RETURNING id, slug",
                          (secrets.token_urlsafe(12), name, thesis, style_rules)).fetchone()
        else:
            r = c.execute("UPDATE profiles SET name = %s, thesis = %s, style_rules = %s, updated_at = now() WHERE id = %s RETURNING id, slug",
                          (name, thesis, style_rules, pid)).fetchone()
            c.execute("DELETE FROM holdings WHERE profile_id = %s", (pid,))
        with c.cursor() as cur:
            cur.executemany("INSERT INTO holdings (profile_id, pos, ticker, qty, buy_price) VALUES (%s, %s, %s, %s, %s)",
                            [(r["id"], i, h["ticker"], h["qty"], h["buy_price"]) for i, h in enumerate(holdings)])
    return r["id"], r["slug"]


def latest_run(c, pid):
    r = c.execute("SELECT data FROM runs WHERE profile_id = %s ORDER BY date DESC LIMIT 1", (pid,)).fetchone()
    return r and r["data"]


def run_before(c, pid, date):
    """The latest run strictly before `date`: the run each new check is compared against."""
    r = c.execute("SELECT data FROM runs WHERE profile_id = %s AND date < %s::date ORDER BY date DESC LIMIT 1", (pid, date)).fetchone()
    return r and r["data"]


def run_on_or_before(c, pid, date):
    r = c.execute("SELECT data FROM runs WHERE profile_id = %s AND date <= %s::date ORDER BY date DESC LIMIT 1", (pid, date)).fetchone()
    return r and r["data"]


def run_dates(c, pid):
    return [r["date"].isoformat() for r in c.execute("SELECT date FROM runs WHERE profile_id = %s ORDER BY date DESC", (pid,))]


def save_run(c, pid, run):
    """One run per profile per price date: a same-day re-run replaces it."""
    c.execute("INSERT INTO runs (profile_id, date, run_no, data) VALUES (%s, %s::date, %s, %s) "
              "ON CONFLICT (profile_id, date) DO UPDATE SET run_no = EXCLUDED.run_no, data = EXCLUDED.data, created_at = now()",
              (pid, run["date"], run["run_no"], Jsonb(run)))


TODAY_IST = "(now() AT TIME ZONE 'Asia/Kolkata')::date"   # the day resets at midnight in India, before the 05:00 IST daily run


def take_check_quota(c, pid, per_profile, total):
    """Counts one check for this profile today. Returns None if allowed, or "profile" / "total" (counting nothing)
    when this profile's daily limit or the app-wide daily limit is already reached."""
    with c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(727001)")  # serialise concurrent checks so the limits can't be overshot
        r = c.execute(f"SELECT COALESCE(SUM(checks), 0) AS total, COALESCE(SUM(checks) FILTER (WHERE profile_id = %s), 0) AS mine "
                      f"FROM check_usage WHERE day = {TODAY_IST}", (pid,)).fetchone()
        if r["mine"] >= per_profile: return "profile"
        if r["total"] >= total: return "total"
        c.execute(f"INSERT INTO check_usage (profile_id, day, checks) VALUES (%s, {TODAY_IST}, 1) "
                  "ON CONFLICT (profile_id, day) DO UPDATE SET checks = check_usage.checks + 1", (pid,))
    return None
