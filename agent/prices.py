"""Holdings -> priced holdings using Yahoo daily candles (no key). Fetch logic as in the original prices.py, plus one fix:
Yahoo can publish the latest day's candle with an empty close for a while after the session ends; that day's final
price is then taken from the quote (regularMarketPrice), but only once the session is over (see _close_from_quote).
Price = last daily close on or before asof (default: today). 52w range from the 1y of candles up to that date."""
import datetime as dt, json, re, urllib.request


def _fetch(sym, asof):
    p1 = int(dt.datetime.combine(asof-dt.timedelta(days=370), dt.time()).timestamp())
    p2 = int(dt.datetime.combine(asof+dt.timedelta(days=1), dt.time()).timestamp())
    for suf in (".NS", ".BO"):
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}{suf}?period1={p1}&period2={p2}&interval=1d"
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20))["chart"]["result"][0]
            off, q = r["meta"].get("gmtoffset", 0), r["indicators"]["quote"][0]
            raw = [(dt.datetime.fromtimestamp(t+off, dt.timezone.utc).date(), c, h, l) for t, c, h, l in zip(r["timestamp"], q["close"], q["high"], q["low"])]
            raw = [x for x in raw if x[0] <= asof]
            rows = [x for x in raw if x[1] is not None]
            if raw and raw[-1][1] is None and (not rows or raw[-1][0] > rows[-1][0]):
                fixed = _close_from_quote(r["meta"], raw[-1])
                if fixed: rows.append(fixed)
            if len(rows) >= 2: return r["meta"], rows, url
        except Exception: pass


def _close_from_quote(meta, candle, now=None):
    """The final price of `candle`'s day from the quote, if its daily close is empty; None unless that session is over.
    Over means the quote was last updated on that day and Yahoo's current trading period is a later session
    (it starts after that update) or has itself ended. During market hours this returns None, so an intraday
    price is never stored as a close."""
    d, _, h, l = candle
    price, t, off = meta.get("regularMarketPrice"), meta.get("regularMarketTime"), meta.get("gmtoffset", 0)
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    if price is None or t is None or not period: return None
    if dt.datetime.fromtimestamp(t+off, dt.timezone.utc).date() != d: return None
    now = now if now is not None else dt.datetime.now(dt.timezone.utc).timestamp()
    if not (period.get("start", 0) > t or now >= period.get("end", float("inf"))): return None
    meta["close_from_quote"] = dict(date=d.isoformat(), time=dt.datetime.fromtimestamp(t+off, dt.timezone.utc).strftime("%H:%M"))
    return (d, price, h if h is not None else meta.get("regularMarketDayHigh", price),
            l if l is not None else meta.get("regularMarketDayLow", price))


def fetch_prices(holdings, asof=None, holdings_label="profile holdings"):
    """holdings: [{ticker, shares, cost, ltp?, day_chg?}]. Returns (priced, unpriced).
    priced is a list of holdings with price, day %, 52-week range and sources; unpriced lists tickers with no Yahoo data and no LTP fallback."""
    asof = asof or dt.date.today()
    out, unpriced = [], []
    for h in holdings:
        name = h["ticker"]; sym = re.sub(r"-[A-Z]{1,2}$", "", name)  # drop series suffix like -BE
        f = _fetch(sym, asof)
        if f:
            meta, rows, url = f; d, p = rows[-1][0], rows[-1][1]; prev = rows[-2][1]
            hi, lo = max(x[2] for x in rows[-252:]), min(x[3] for x in rows[-252:])
            src = dict(price_symbol=meta["symbol"], price_exchange=meta["exchangeName"], price_page=f"https://finance.yahoo.com/quote/{meta['symbol']}/history", price_api=url, price_date=d.isoformat(), price_time=(f"close of {d.isoformat()}" if meta.get("close_from_quote", {}).get("date") != d.isoformat() else
                       f"close of {d.isoformat()}, from Yahoo's quote at {meta['close_from_quote']['time']} exchange time (daily candle not yet published)"), holdings_file=f"{holdings_label}, row '{name}'")
        elif h.get("ltp") is not None:  # fallback only valid for live runs
            p, prev, hi, lo = float(h["ltp"]), None, None, None
            src = dict(price_symbol=None, price_exchange=None, price_page=None, price_api=None, price_date=asof.isoformat(), price_time="Zerodha CSV LTP, not independently verified", holdings_file=f"{holdings_label}, row '{name}'")
        else:
            unpriced.append(name); continue
        out.append(dict(ticker=name, shares=float(h["shares"]), cost=float(h["cost"]), price=round(p, 2),
                        day_pct=round((p/prev-1)*100, 2) if prev else float(h.get("day_chg") or 0), high52=hi and round(hi, 2), low52=lo and round(lo, 2), sources=src))
    return out, unpriced
