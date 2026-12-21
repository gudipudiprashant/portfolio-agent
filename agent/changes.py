"""Run building and "changed since last run" with hysteresis. Logic unchanged from the original compare.py.
A threshold is flagged when crossed, and flagged back only after moving buffer_pct past it.
After a threshold flag, further threshold flags for that stock wait cooldown_runs runs. Verdict changes are never held back."""
import os, tomllib

THRESHOLDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "thresholds.toml")


def load_thresholds(path=THRESHOLDS):
    with open(path, "rb") as f:
        return {k: float(v) for k, v in tomllib.load(f).items()}


def build_current(prices, verdicts):
    """prices: priced holdings list; verdicts: {ticker: {verdict, reason}} -> per-ticker run rows."""
    total = sum(p["shares"]*p["price"] for p in prices)
    cur = {}
    for p in prices:
        v = verdicts[p["ticker"]]
        cur[p["ticker"]] = dict(shares=p["shares"], cost=p["cost"], price=p["price"], day_pct=p["day_pct"], high52=p.get("high52"), low52=p.get("low52"), x_cost=round(p["price"]/p["cost"], 3),
            weight_pct=round(p["shares"]*p["price"]/total*100, 2), verdict=v["verdict"], reason=v["reason"], sources=p["sources"])
    return cur


def step(hi, v, level, buf):
    """Hysteresis: go high at >= level, go low only at <= level*(1-buf). Returns (new_state, event or None)."""
    if not hi and v >= level: return True, "above"
    if hi and v <= level*(1-buf): return False, "below"
    return hi, None


def diff(prev, cur, th):
    """prev: the previous run dict (or None); cur: build_current() output; th: thresholds.
    Returns (run_no, state, changes, suppressed); changes is [(ticker, row, [why...])]."""
    buf, cool = th.get("buffer_pct", 0)/100, int(th.get("cooldown_runs", 0))
    pstate = (prev or {}).get("state", {})
    run_no = (prev or {}).get("run_no", 0) + 1
    state, changes, suppressed = {}, [], []
    for t, c in cur.items():
        o = prev["holdings"].get(t) if prev else None
        ps = pstate.get(t) or (dict(stretch=o["x_cost"] >= th["stretch_x_cost"], big=o["weight_pct"] >= th["small_position_weight_pct"], last_flag_run=-10**6) if o else None)
        if ps is None:  # new holding, or the very first run: just record state
            state[t] = dict(stretch=c["x_cost"] >= th["stretch_x_cost"], big=c["weight_pct"] >= th["small_position_weight_pct"], last_flag_run=-10**6)
            if prev: changes.append((t, c, ["New holding"]))
            continue
        why, st = [], dict(ps)
        st.setdefault("rep_stretch", ps["stretch"]); st.setdefault("rep_big", ps["big"])  # what the user was last told
        if o and o["verdict"] != c["verdict"]: why.append(f"Verdict changed {o['verdict']} to {c['verdict']}")
        L, W = th["stretch_x_cost"], th["small_position_weight_pct"]
        st["stretch"], _ = step(ps["stretch"], c["x_cost"], L, buf)
        st["big"], _ = step(ps["big"], c["weight_pct"], W, buf)
        msgs = []
        if st["stretch"] != st["rep_stretch"]:
            msgs.append(("rep_stretch", st["stretch"], f"Above {L:g}x cost: now {c['x_cost']:.2f}x" if st["stretch"] else f"Back below {L:g}x cost (clears at {L*(1-buf):.2f}x): now {c['x_cost']:.2f}x"))
        if st["big"] != st["rep_big"]:
            msgs.append(("rep_big", st["big"], f"Grew past {W:g}% of portfolio: now {c['weight_pct']:.2f}%, no longer watchlist size" if st["big"] else f"Shrank under {W*(1-buf):.2f}% of portfolio: now {c['weight_pct']:.2f}%, watchlist size"))
        for key, val, x in msgs:
            if run_no - ps["last_flag_run"] <= cool: suppressed.append(f"{t}: {x} (held by cooldown, last flagged run {ps['last_flag_run']}, now run {run_no}; will be reported when it ends if still true)")
            else: why.append(x); st[key] = val; st["last_flag_run"] = run_no
        state[t] = st
        if why: changes.append((t, c, why))
    for t, o in (prev or {}).get("holdings", {}).items():  # sold out since last run
        if t not in cur: changes.append((t, o, ["Removed since last run"]))
    return run_no, state, changes, suppressed
