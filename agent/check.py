"""The per-stock thesis check: asks Claude (Messages API over urllib) for a verdict per holding.
The key comes from ANTHROPIC_API_KEY; the model from CLAUDE_MODEL (default Haiku 5.5)."""
import datetime as dt, json, os, time, urllib.error, urllib.request
from typing import NamedTuple

VERDICTS = ("KEEP", "ADD", "TRIM", "SELL", "REVIEW", "WATCH")
PROMPT = os.path.join(os.path.dirname(__file__), "prompt.md")

API_URL = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
API_VERSION = "2026-10-21"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
EFFORT = os.environ.get("CLAUDE_EFFORT", "medium")   # the default on Haiku 5.5 and Sonnet 5.6, set explicitly; "low" is the cost lever if quality holds
MAX_TOKENS = 16000         # room for thinking plus ~25 short reasons; non-streaming stays well under timeouts
TIMEOUT_S = 180
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
# USD per million (input, output) tokens, checked 2026-12-22. Haiku's is for prompts up to 100k tokens.
PRICES = {"claude-sonnet-5-6": (2, 10), "claude-sonnet-5-5": (2, 10), "claude-sonnet-5": (2, 10),
          "claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20), "claude-haiku-5-5": (0.10, 0.50)}
# Models where the API can retry a safety refusal on a recommended fallback model (beta).
FALLBACK_MODELS = {"claude-sonnet-5-6", "claude-sonnet-5-5", "claude-opus-5-6", "claude-opus-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Reply(NamedTuple):
    text: str
    usage: dict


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
    """POST /v1/messages and return the reply's text and token usage.
    Retries rate limits, overload and server errors with backoff; raises on anything else."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key: raise RuntimeError("ANTHROPIC_API_KEY is not set")
    req = dict(model=MODEL, max_tokens=MAX_TOKENS, output_config=dict(effort=EFFORT),
               messages=[dict(role="user", content=prompt)])
    headers = {"content-type": "application/json", "x-api-key": key, "anthropic-version": API_VERSION}
    if MODEL in FALLBACK_MODELS:
        req["fallbacks"] = "default"; headers["anthropic-beta"] = FALLBACK_BETA
    body = json.dumps(req).encode()
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(API_URL, body, headers, method="POST"), timeout=TIMEOUT_S) as r:
                msg = json.load(r)
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code not in RETRY_STATUS or attempt == 3:
                raise RuntimeError(f"Claude API error {e.code}: {detail}")
            wait = float(e.headers.get("retry-after") or 2 ** attempt * 2)
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 3: raise RuntimeError(f"Claude API unreachable: {e}")
            wait = 2 ** attempt * 2
        time.sleep(min(wait, 60))
    if msg.get("stop_reason") == "refusal":
        raise RuntimeError("Claude declined this request (stop_reason: refusal).")
    text = "".join(b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text")
    return Reply(text, dict(msg.get("usage") or {}, model=msg.get("model"), stop_reason=msg.get("stop_reason")))


def parse_reply(reply):
    """The JSON object in a reply (text, or an already-parsed dict from a test stub); {} if there is none."""
    if isinstance(reply, dict): return reply
    try:
        got = json.loads(reply[reply.index("{"):reply.rindex("}")+1])
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


def cost_usd(usage_list):
    """(input tokens, output tokens, USD) of a run's Claude calls, from the API's reported usage.
    Thinking counts as output. Each attempt is priced at its own model, including a declined attempt before a
    fallback (listed in usage.iterations). Unknown models are priced as Sonnet."""
    i = o = usd = 0
    for u in usage_list:
        for a in u.get("iterations") or [u]:
            ai = a.get("input_tokens", 0) + a.get("cache_creation_input_tokens", 0) + a.get("cache_read_input_tokens", 0)
            ao = a.get("output_tokens", 0)
            pin, pout = PRICES.get(a.get("model") or u.get("model"), PRICES["claude-sonnet-5-6"])
            i += ai; o += ao; usd += (ai*pin + ao*pout) / 1e6
    return i, o, usd


def judge(thesis, style_rules, prices, prev_verdicts, th, today=None, ask=_ask_claude):
    """Returns (verdicts, transcript). verdicts is {ticker: {verdict, reason}} for every priced holding;
    transcript is {model, prompt, replies, usage}, saved with the run.
    `ask` takes the prompt and returns a Reply, plain text, or (in tests) a verdict dict.
    Missing or invalid answers are retried once, then marked REVIEW so the run still completes."""
    prompt = build_prompt(thesis, style_rules, prices, prev_verdicts, th, today)
    tickers = [p["ticker"] for p in prices]
    ok = lambda v: isinstance(v, dict) and v.get("verdict") in VERDICTS and isinstance(v.get("reason"), str)
    replies, usage, got = [], [], {}
    for _ in range(2):
        reply = ask(prompt)
        if isinstance(reply, Reply): usage.append(reply.usage); reply = reply.text
        replies.append(reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False))
        got = {**got, **{k: v for k, v in parse_reply(reply).items() if ok(v)}}
        if all(t in got for t in tickers): break
    if not got:
        raise RuntimeError(f"Claude did not return JSON: {replies[-1].strip()[:500]}")
    verdicts = {t: (dict(verdict=got[t]["verdict"], reason=got[t]["reason"]) if t in got else
                    dict(verdict="REVIEW", reason="The thesis check returned no valid verdict for this holding; re-run to try again."))
                for t in tickers}
    answered = sorted({u["model"] for u in usage if u.get("model")})   # differs from MODEL after a fallback
    return verdicts, dict(model=", ".join(answered) or MODEL, prompt=prompt, replies=replies, usage=usage)
