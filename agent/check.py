"""The per-stock thesis check: asks Claude for a verdict per holding.
Uses the `claude` CLI for now. TODO: move to the Anthropic API (see README)."""
import datetime as dt, json, os, subprocess

VERDICTS = ("KEEP", "ADD", "TRIM", "SELL", "REVIEW", "WATCH")
PROMPT = os.path.join(os.path.dirname(__file__), "prompt.md")
TIMEOUT_S = 900


def build_prompt(thesis, style_rules, prices, prev_verdicts, th, today=None):
    total = sum(p["shares"]*p["price"] for p in prices)
    rows = [dict(ticker=p["ticker"], shares=p["shares"], cost=p["cost"], price=p["price"], day_pct=p["day_pct"],
                 high52=p["high52"], low52=p["low52"], x_cost=round(p["price"]/p["cost"], 3),
                 weight_pct=round(p["shares"]*p["price"]/total*100, 2)) for p in prices]
    return open(PROMPT).read().format(
        today=(today or dt.date.today()).isoformat(), thesis=thesis.strip() or "(none given)",
        style_rules=style_rules.strip() or "(none given)", equal_weight=100/max(len(prices), 1),
        holdings_json=json.dumps(rows, indent=1), prev_json=json.dumps(prev_verdicts or {}, indent=1, ensure_ascii=False),
        stretch_x_cost=th["stretch_x_cost"], small_position_weight_pct=th["small_position_weight_pct"])


def _ask_claude(prompt):
    """Sends the prompt to the claude CLI and returns its raw text reply."""
    r = subprocess.run(["claude", "-p", "--tools", "", "--no-session-persistence", "--output-format", "text"],
                       input=prompt, capture_output=True, text=True, timeout=TIMEOUT_S)
    if r.returncode != 0:
        raise RuntimeError(f"claude CLI failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:500]}")
    return r.stdout


def parse_reply(reply):
    """The JSON object in a reply (text, or an already-parsed dict from a test stub); {} if there is none."""
    if isinstance(reply, dict): return reply
    try:
        got = json.loads(reply[reply.index("{"):reply.rindex("}")+1])
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


def judge(thesis, style_rules, prices, prev_verdicts, th, today=None, ask=_ask_claude):
    """Returns (verdicts, transcript). verdicts is {ticker: {verdict, reason}} for every priced holding;
    transcript is {prompt, replies} with Claude's raw replies, saved with the run.
    Missing or invalid answers are retried once, then marked REVIEW so the run still completes."""
    prompt = build_prompt(thesis, style_rules, prices, prev_verdicts, th, today)
    tickers = [p["ticker"] for p in prices]
    ok = lambda v: isinstance(v, dict) and v.get("verdict") in VERDICTS and isinstance(v.get("reason"), str)
    replies, got = [], {}
    for _ in range(2):
        reply = ask(prompt)
        replies.append(reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False))
        got = {**got, **{k: v for k, v in parse_reply(reply).items() if ok(v)}}
        if all(t in got for t in tickers): break
    if not got:
        raise RuntimeError(f"claude did not return JSON: {replies[-1].strip()[:500]}")
    verdicts = {t: (dict(verdict=got[t]["verdict"], reason=got[t]["reason"]) if t in got else
                    dict(verdict="REVIEW", reason="The thesis check returned no valid verdict for this holding; re-run to try again."))
                for t in tickers}
    return verdicts, dict(prompt=prompt, replies=replies)
