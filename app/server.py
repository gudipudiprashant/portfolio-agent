"""Web app around the portfolio agent. Standard library HTTP; Postgres through app/db.py.
    python3 -m app.server   -> binds HOST (default 0.0.0.0) on PORT (default 8000)
Profiles live at unguessable /p/<slug> URLs; a cookie remembers the visitor's own profile.
POST /run-daily (header X-Run-Secret = RUN_SECRET) re-checks every profile, for the scheduled job.
"""
import datetime as dt, hmac, html, json, os, re, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from string import Template
from urllib.parse import parse_qs, quote, urlsplit
from . import db
from agent.check import cost_usd
from .jobs import run_all, run_profile

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", 8000))
RUN_SECRET = os.environ.get("RUN_SECRET", "")
CHECKS_PER_PROFILE = int(os.environ.get("CHECKS_PER_PROFILE", 10))  # checks per profile per India-time day
CHECKS_PER_DAY = int(os.environ.get("CHECKS_PER_DAY", 50))          # backstop across all profiles: new profiles are free to create
USD_INR = float(os.environ.get("USD_INR", 96))                 # for showing each run's cost in rupees
DISCLAIMER = "Holdings and theses are sent to an AI model; this checks your own thesis and is not investment advice."
SLUG = r"[A-Za-z0-9_-]{8,40}"
LABELS = dict(KEEP="Hold", ADD="Add", TRIM="Trim", SELL="Sell", REVIEW="Review", WATCH="Watch")
e = html.escape

# Background runs, keyed by profile id. A check takes a minute or two.
RUNNING, ERRORS, LOCK = {}, {}, threading.Lock()
DAILY = {"running": False}


def start_run(pid, asof=None):
    """Starts a background check unless one is running or today's limit is reached. Returns an error message or None."""
    with LOCK:
        if pid in RUNNING: return None
        c = db.connect()
        try: over = db.take_check_quota(c, pid, CHECKS_PER_PROFILE, CHECKS_PER_DAY)
        finally: c.close()
        if over == "profile": return f"This profile has used its {CHECKS_PER_PROFILE} checks for today. The limit resets at midnight India time."
        if over == "total": return "The app has reached its overall limit of checks for today. Try again after midnight India time."
        RUNNING[pid] = time.time(); ERRORS.pop(pid, None)
    def work():
        try: run_profile(pid, asof)
        except Exception as ex:
            traceback.print_exc(); ERRORS[pid] = str(ex)
        finally:
            with LOCK: RUNNING.pop(pid, None)
    threading.Thread(target=work, daemon=True).start()
    return None


def start_daily():
    """Re-checks every profile, one at a time, in the background. Returns False if a daily run is already going."""
    with LOCK:
        if DAILY["running"]: return False
        DAILY["running"] = True
    def skip(pid):
        if pid in RUNNING: return True
        c = db.connect()
        try: return db.take_check_quota(c, pid, CHECKS_PER_PROFILE, CHECKS_PER_DAY) is not None
        finally: c.close()
    def work():
        try:
            ok, failed = run_all(skip=skip, log=lambda m: print("[run-daily]", m, flush=True))
            print(f"[run-daily] done: {ok} ok, {failed} failed", flush=True)
        finally: DAILY["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return True


def parse_form(body):
    f = parse_qs(body, keep_blank_values=True)
    one = lambda k: (f.get(k) or [""])[0].strip()
    p = dict(name=one("name") or "My portfolio", thesis=one("thesis"), style_rules=one("style_rules"), holdings=[])
    errors, seen = [], set()
    for t, q, b in zip(f.get("ticker", []), f.get("qty", []), f.get("buy_price", [])):
        t = t.strip().upper()
        if not (t or q.strip() or b.strip()): continue
        try:
            q, b = float(q.replace(",", "")), float(b.replace(",", ""))
            if not t or q <= 0 or b <= 0: raise ValueError
        except ValueError:
            errors.append(f"{t or 'A row'}: needs a ticker, a quantity above 0 and a buy price above 0."); continue
        if t in seen: errors.append(f"{t} is listed twice."); continue
        seen.add(t); p["holdings"].append(dict(ticker=t, qty=q, buy_price=b))
    if not p["holdings"]: errors.append("Add at least one holding.")
    if not p["thesis"]: errors.append("Write your thesis: the check judges every stock against it.")
    return p, errors


def money(x): return f"₹{x:,.2f}"


def range52(h):
    """52-week range with where today's price sits in it; empty for runs saved before the range was stored."""
    lo, hi = h.get("low52"), h.get("high52")
    if lo is None or hi is None: return ""
    pos = (h["price"]-lo)/(hi-lo)*100 if hi > lo else 50
    return (f"<div class='wide'><dt>52-week range</dt><dd>{money(lo)} – {money(hi)} · "
            f"<span class='muted'>{'at the high' if pos >= 98 else 'at the low' if pos <= 2 else f'{pos:.0f}% of the way up'}</span></dd></div>")


def claude_html(run):
    """The exact prompt and Claude's raw replies for a run, for answering 'why this verdict?'."""
    t = run.get("claude")
    if not t: return ""
    replies = "".join(f"<h3>Reply{' ' + str(i+1) if len(t['replies']) > 1 else ''}</h3><pre>{e(r)}</pre>" for i, r in enumerate(t["replies"]))
    retry = " (retried once: the first reply was missing verdicts)" if len(t["replies"]) > 1 else ""
    cost = ""
    if t.get("usage"):
        i, o, usd = cost_usd(t["usage"])
        cost = f" · {e(t.get('model', ''))}: {i:,} input + {o:,} output tokens ≈ ${usd:.4f} (₹{usd*USD_INR:.2f})"
    return (f"<details class='transcript'><summary>What Claude saw and said{retry}{cost}</summary>"
            f"<h3>Prompt</h3><pre>{e(t['prompt'])}</pre>{replies}</details>")


def card(t, h):
    gain = (h["price"]/h["cost"]-1)*100
    s = h["sources"]
    price_src = (f"<a href='{e(s['price_page'])}'>{e(s['price_symbol'])}, {e(s['price_exchange'])}</a> (<a href='{e(s['price_api'])}'>raw data</a>, {e(s['price_time'])})"
                 if s.get("price_page") else "price from Zerodha CSV LTP, not independently verified")
    v = h["verdict"]
    return f"""<article class="card v-{v.lower()}">
<header><h3>{e(t)}</h3><span class="badge">{LABELS.get(v, v)}</span></header>
<p class="reason">{e(h['reason'])}</p>
<dl><div><dt>Price</dt><dd>{money(h['price'])} <span class="{'up' if h['day_pct'] >= 0 else 'down'}">{h['day_pct']:+.2f}%</span></dd></div>
<div><dt>Vs cost</dt><dd class="{'up' if gain >= 0 else 'down'}">{gain:+.1f}% · {h['x_cost']:.2f}x</dd></div>
<div><dt>Holding</dt><dd>{h['shares']:g} @ {money(h['cost'])}</dd></div>
<div><dt>Weight</dt><dd>{h['weight_pct']:.2f}%</dd></div>{range52(h)}</dl>
<details class="src"><summary>Sources</summary><p>Price, 52-week range and day %: {price_src}. Shares and cost: {e(s['holdings_file'])}.
Weight and gain vs cost are computed from these. Reason: judgement from your thesis + the data above. Any claim about the business itself is general knowledge, not sourced, so verify it.</p></details>
</article>"""


def results_html(run, pid):
    if not run:
        return "" if pid in RUNNING else "<p class='muted'>No checks yet. Submit the form below to run one.</p>"
    rows = sorted(run["holdings"].items(), key=lambda kv: -kv[1]["weight_pct"])
    total = sum(h["shares"]*h["price"] for _, h in rows); cost = sum(h["shares"]*h["cost"] for _, h in rows)
    counts = {}
    for _, h in rows: counts[h["verdict"]] = counts.get(h["verdict"], 0) + 1
    summary = f"{len(rows)} holdings · {money(total)} · {(total/cost-1)*100:+.1f}% vs cost · " + " · ".join(f"{n} {LABELS[k]}" for k, n in sorted(counts.items(), key=lambda kv: list(LABELS).index(kv[0])))
    out = f"<section><h2>Check for {e(run['date'])} <span class='muted'>(run {run['run_no']})</span></h2><p class='summary'>{summary}</p>"
    if run.get("unpriced"):
        out += f"<p class='warn'>No price found for {e(', '.join(run['unpriced']))}, so these were left out. Check the NSE symbol.</p>"
    out += "<div class='cards'>" + "".join(card(t, h) for t, h in rows) + "</div></section>"
    ch = run.get("changes", [])
    if not run.get("prev_date"): body = f"<p class='muted'>Baseline saved for {e(run['date'])}. Nothing to compare yet: changes appear from the next trading day's run.</p>"
    elif not ch: body = f"<p class='muted'>No verdict changes or threshold crossings since {e(run['prev_date'])}.</p>"
    else: body = "<ul class='changes'>" + "".join(f"<li><b>{e(c['ticker'])}</b> <span class='badge v-{c['verdict'].lower()}'>{LABELS.get(c['verdict'], c['verdict'])}</span><ul>{''.join('<li>'+e(w)+'</li>' for w in c['why'])}</ul></li>" for c in ch) + "</ul>"
    sup = run.get("suppressed") or []
    note = (f"<p class='muted small'>{len(sup)} threshold wobble(s) held back by the buffer or cooldown.</p>" if sup else "")
    since = f" since {e(run['prev_date'])}" if run.get("prev_date") else ""
    th = run.get("thresholds") or {}
    rule = f"Only verdict changes, new or removed holdings, and crossings of {th.get('stretch_x_cost', 5):g}x cost or {th.get('small_position_weight_pct', 1):g}% weight are shown."
    if "buffer_pct" in th and "cooldown_runs" in th:
        rule += f" A crossing clears only {th['buffer_pct']:g}% past the line, and after a flag that stock's threshold flags wait {th['cooldown_runs']:g} runs."
    return out + f"<section><h2>Changed{since}</h2>{body}{note}<p class='muted small'>{rule}</p></section>" + claude_html(run)


def holding_row(h=None):
    h = h or {}
    v = lambda k: e(f"{h[k]:g}") if k in h else ""
    return (f"<tr><td><input name=ticker value='{e(h.get('ticker', ''))}' placeholder='INFY' autocapitalize=characters></td>"
            f"<td><input name=qty value='{v('qty')}' inputmode=decimal placeholder='10'></td>"
            f"<td><input name=buy_price value='{v('buy_price')}' inputmode=decimal placeholder='1250.50'></td>"
            f"<td><button type=button class='link rm' aria-label='Remove row'>×</button></td></tr>")


def page(profile, run=None, errors=(), dates=(), notice=""):
    pid, slug = profile["id"], profile.get("slug")
    running = pid in RUNNING
    status = ""
    if running: status = "<p class='status' id=status>Running the thesis check: fetching prices, then asking Claude. This page refreshes when it's done.</p>"
    elif pid in ERRORS: status = f"<p class='warn'>The last check failed: {e(ERRORS[pid])}</p>"
    if notice: status += f"<p class='status'>{e(notice)}</p>"
    if errors: status += "<div class='warn'><b>Fix these first:</b><ul>" + "".join(f"<li>{e(x)}</li>" for x in errors) + "</ul></div>"
    is_new = pid is None
    tpl = Template(open(os.path.join(HERE, "templates", "index.html")).read())
    return tpl.substitute(
        title=e(profile["name"]), status=status, disclaimer=e(DISCLAIMER),
        results=results_html(run, pid) if not is_new else "",
        action="/new" if is_new else f"/p/{slug}",
        form_title="New profile" if is_new else "Your thesis and holdings",
        form_open="open" if (is_new or not run or errors) else "",
        name=e(profile["name"]), thesis=e(profile["thesis"]), style_rules=e(profile["style_rules"]),
        rows="".join(holding_row(h) for h in profile["holdings"]) + holding_row(),
        count=len(profile["holdings"]),
        submit="Create profile and run check" if is_new else "Save and run check",
        rerun="" if is_new else tools_html(slug, running, run, dates),
        row_tpl=holding_row(), running="true" if running else "false", slug=json.dumps(slug))


def tools_html(slug, running, run, dates):
    dis = "disabled" if running else ""
    today = dt.date.today().isoformat()
    out = (f"<form method=post action='/p/{slug}/rerun' class=inline><button {dis}>Re-run check</button>"
           f"<label class=inline-label>as of <input type=date name=asof max='{today}'></label></form>"
           "<span class='muted small'>Leave the date empty for the latest prices. A past date uses the last close on or before it.</span>"
           "<p class='muted small'>This page's address is private to you: bookmark it, as it's the only way back to this profile from another browser.</p>")
    if len(dates) > 1:
        opts = "".join(f"<option value='{d}'{' selected' if run and d == run['date'] else ''}>{d}</option>" for d in dates)
        out += f"<form method=get action='/p/{slug}' class=inline><label class=inline-label>Past runs <select name=date onchange='this.form.submit()'>{opts}</select></label></form>"
    return out


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="text/html; charset=utf-8", headers=()):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")  # profile URLs are the only key; don't leak them in Referer
        for k, v in headers: self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def redirect(self, to, cookie_slug=None):
        self.send_response(303); self.send_header("Location", to); self.send_header("Referrer-Policy", "no-referrer")
        if cookie_slug:
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            self.send_header("Set-Cookie", f"profile={cookie_slug}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax{secure}")
        self.end_headers()

    def cookie_slug(self):
        m = re.search(rf"(?:^|;\s*)profile=({SLUG})(?:;|$)", self.headers.get("Cookie", ""))
        return m and m[1]

    def do_GET(self):
        u = urlsplit(self.path); path, qs = u.path, parse_qs(u.query)
        if path == "/healthz": return self.send(200, "ok", "text/plain")
        if path == "/static/style.css":
            return self.send(200, open(os.path.join(HERE, "static", "style.css"), "rb").read(), "text/css; charset=utf-8")
        c = db.connect()
        try:
            if path == "/":
                slug = self.cookie_slug()
                return self.redirect(f"/p/{slug}" if slug and db.get_profile_by_slug(c, slug) else "/new")
            if path == "/new":
                return self.send(200, page(dict(id=None, name="My portfolio", thesis="", style_rules="", holdings=[])))
            m = re.fullmatch(rf"/p/({SLUG})(/status)?", path)
            if m:
                p = db.get_profile_by_slug(c, m[1])
                if not p: return self.send(404, "No such profile. <a href='/'>Home</a>")
                pid = p["id"]
                if m[2]: return self.send(200, json.dumps(dict(running=pid in RUNNING, error=ERRORS.get(pid))), "application/json")
                want = (qs.get("date") or [""])[0]
                run = db.run_on_or_before(c, pid, want) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", want) else db.latest_run(c, pid)
                notice = (qs.get("notice") or [""])[0][:300]
                return self.send(200, page(p, run, dates=db.run_dates(c, pid), notice=notice))
            self.send(404, "Not found")
        finally: c.close()

    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        if length > 200_000: return self.send(413, "Form too large")
        body = self.rfile.read(length).decode()
        if path == "/run-daily":
            given = self.headers.get("X-Run-Secret", "")
            if not RUN_SECRET or not hmac.compare_digest(given.encode(), RUN_SECRET.encode()):
                return self.send(403, json.dumps(dict(error="forbidden")), "application/json")
            started = start_daily()
            return self.send(202, json.dumps(dict(started=started, note=None if started else "a daily run is already in progress")), "application/json")
        c = db.connect()
        try:
            m = re.fullmatch(rf"/p/({SLUG})/rerun", path)
            if m:
                p = db.get_profile_by_slug(c, m[1])
                if not p: return self.send(404, "No such profile.")
                slug = p["slug"]
                raw = (parse_qs(body).get("asof") or [""])[0].strip()
                try: asof = dt.date.fromisoformat(raw) if raw else None
                except ValueError: return self.redirect(f"/p/{slug}?notice=" + quote(f"'{raw}' is not a date."))
                if asof and asof > dt.date.today(): return self.redirect(f"/p/{slug}?notice=" + quote("Pick today or an earlier date."))
                err = start_run(p["id"], asof)
                if err: return self.redirect(f"/p/{slug}?notice=" + quote(err))
                return self.redirect(f"/p/{slug}" + (f"?date={asof}" if asof else ""))
            m = re.fullmatch(rf"/p/({SLUG})|/new", path)
            if not m: return self.send(404, "Not found")
            existing = db.get_profile_by_slug(c, m[1]) if m[1] else None
            if m[1] and not existing: return self.send(404, "No such profile.")
            form, errors = parse_form(body)
            if errors:
                form.update(id=existing and existing["id"], slug=existing and existing["slug"])
                return self.send(400, page(form, existing and db.latest_run(c, existing["id"]), errors))
            pid, slug = db.save_profile(c, existing and existing["id"], form["name"], form["thesis"], form["style_rules"], form["holdings"])
            err = start_run(pid)
            self.redirect(f"/p/{slug}" + (f"?notice={quote(err)}" if err else ""), cookie_slug=slug)
        finally: c.close()

    def log_message(self, fmt, *args): pass


if __name__ == "__main__":
    print(f"Portfolio app listening on {HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
