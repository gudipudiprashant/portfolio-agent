"""SQLite storage: profiles, their holdings, and run history (one JSON run per profile per price date)."""
import json, os, sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("PORTFOLIO_DB", os.path.join(ROOT, "data", "app.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, thesis TEXT NOT NULL, style_rules TEXT NOT NULL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS holdings (
  profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE, pos INTEGER NOT NULL,
  ticker TEXT NOT NULL, qty REAL NOT NULL, buy_price REAL NOT NULL, PRIMARY KEY (profile_id, ticker));
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  date TEXT NOT NULL, run_no INTEGER NOT NULL, data TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (profile_id, date));
"""


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(SCHEMA)
    return c


def list_profiles(c):
    return [dict(r) for r in c.execute("SELECT id, name, updated_at FROM profiles ORDER BY updated_at DESC, id DESC")]


def latest_profile_id(c):
    r = c.execute("SELECT id FROM profiles ORDER BY updated_at DESC, id DESC LIMIT 1").fetchone()
    return r and r["id"]


def get_profile(c, pid):
    p = c.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
    if not p: return None
    p = dict(p)
    p["holdings"] = [dict(r) for r in c.execute("SELECT ticker, qty, buy_price FROM holdings WHERE profile_id = ? ORDER BY pos", (pid,))]
    return p


def save_profile(c, pid, name, thesis, style_rules, holdings):
    """Create (pid=None) or update a profile and replace its holdings. Returns the id."""
    with c:
        if pid is None:
            pid = c.execute("INSERT INTO profiles (name, thesis, style_rules) VALUES (?, ?, ?)", (name, thesis, style_rules)).lastrowid
        else:
            c.execute("UPDATE profiles SET name = ?, thesis = ?, style_rules = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (name, thesis, style_rules, pid))
            c.execute("DELETE FROM holdings WHERE profile_id = ?", (pid,))
        c.executemany("INSERT INTO holdings (profile_id, pos, ticker, qty, buy_price) VALUES (?, ?, ?, ?, ?)",
                      [(pid, i, h["ticker"], h["qty"], h["buy_price"]) for i, h in enumerate(holdings)])
    return pid


def latest_run(c, pid):
    r = c.execute("SELECT data FROM runs WHERE profile_id = ? ORDER BY date DESC LIMIT 1", (pid,)).fetchone()
    return r and json.loads(r["data"])


def run_before(c, pid, date):
    """The latest run strictly before `date`, the run each new check is compared against."""
    r = c.execute("SELECT data FROM runs WHERE profile_id = ? AND date < ? ORDER BY date DESC LIMIT 1", (pid, date)).fetchone()
    return r and json.loads(r["data"])


def run_dates(c, pid):
    return [r["date"] for r in c.execute("SELECT date FROM runs WHERE profile_id = ? ORDER BY date DESC", (pid,))]


def run_on_or_before(c, pid, date):
    r = c.execute("SELECT data FROM runs WHERE profile_id = ? AND date <= ? ORDER BY date DESC LIMIT 1", (pid, date)).fetchone()
    return r and json.loads(r["data"])


def save_run(c, pid, run):
    """One run per profile per price date: a same-day re-run replaces it."""
    with c:
        c.execute("INSERT INTO runs (profile_id, date, run_no, data) VALUES (?, ?, ?, ?) "
                  "ON CONFLICT (profile_id, date) DO UPDATE SET run_no = excluded.run_no, data = excluded.data, created_at = CURRENT_TIMESTAMP",
                  (pid, run["date"], run["run_no"], json.dumps(run, ensure_ascii=False)))
