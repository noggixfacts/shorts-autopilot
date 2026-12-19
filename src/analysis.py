"""Turns daily candles into checked facts: what happened yesterday, the trend, key levels, what broke,
and what to watch. Every number the script may say comes from here (the quality check enforces it)."""
from __future__ import annotations

import datetime as dt
import math


def money(x: float) -> str:
    if x >= 1000:
        return f"${x:,.0f}"
    if x >= 1:
        return f"${x:,.2f}"
    return f"${x:.4f}"


def pct(x: float) -> str:
    return f"{x:+.1f}%"


def _sma(c: list[float], n: int) -> float | None:
    return sum(c[-n:]) / n if len(c) >= n else None


def _rsi(c: list[float], n: int = 14) -> float | None:
    if len(c) < n + 2:
        return None
    gains = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    losses = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for g, l in zip(gains[n:], losses[n:]):
        ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + l) / n
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def _atr(rows: list[dict], n: int = 14) -> float:
    tr = [max(r["h"] - r["l"], abs(r["h"] - p["c"]), abs(r["l"] - p["c"])) for p, r in zip(rows, rows[1:])]
    return sum(tr[-n:]) / min(n, len(tr))


def _levels(rows: list[dict], atr: float, lookback: int = 150, w: int = 4) -> list[dict]:
    """Swing highs/lows of the last `lookback` days, merged when within half an ATR; strength = touches."""
    rs = rows[-lookback:-1]          # yesterday is judged against levels made before it
    piv = []
    for i in range(w, len(rs) - w):
        win = rs[i - w:i + w + 1]
        if rs[i]["h"] == max(x["h"] for x in win):
            piv.append((rs[i]["h"], rs[i]["t"]))
        if rs[i]["l"] == min(x["l"] for x in win):
            piv.append((rs[i]["l"], rs[i]["t"]))
    piv.sort()
    groups: list[list] = []
    for p in piv:
        if groups and p[0] - groups[-1][-1][0] <= atr * 0.5:
            groups[-1].append(p)
        else:
            groups.append([p])
    out = [{"price": sum(x[0] for x in g) / len(g), "touches": len(g), "last": max(x[1] for x in g)} for g in groups]
    return out


def _since(rows: list[dict], value: float, higher: bool) -> str | None:
    """Last date before yesterday with a close at least as high (or low) as `value`."""
    for r in reversed(rows[:-1]):
        if (r["c"] >= value) if higher else (r["c"] <= value):
            return r["t"]
    return None


def _nice_date(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x:%A} {x.day} {x:%B}"


def analyse(asset: dict, rows: list[dict], source: str) -> dict:
    c = [r["c"] for r in rows]
    y, p = rows[-1], rows[-2]
    atr = _atr(rows)
    chg = (y["c"] / p["c"] - 1) * 100
    rng = y["h"] - y["l"]
    pos = (y["c"] - y["l"]) / rng if rng else 0.5
    f: dict = {
        "asset": asset["name"], "symbol": asset["symbol"], "kind": asset.get("kind", "crypto"),
        "source": source, "date": y["t"], "day": _nice_date(y["t"]),
        "close": money(y["c"]), "open": money(y["o"]), "high": money(y["h"]), "low": money(y["l"]),
        "change": pct(chg), "change_usd": money(abs(y["c"] - p["c"])), "up": chg >= 0,
        "range": money(rng), "range_vs_normal": round(rng / atr, 1) if atr else 1.0,
        "closed_near": "the high" if pos > 0.8 else "the low" if pos < 0.2 else "the middle of its range",
    }
    for n in (7, 30):
        if len(c) > n:
            f[f"change_{n}d"] = pct((c[-1] / c[-1 - n] - 1) * 100)
    sma = {n: _sma(c, n) for n in (20, 50, 200)}
    f["ma"] = {f"{n}-day average": money(v) for n, v in sma.items() if v}
    f["above_ma"] = {f"{n}-day average": c[-1] > v for n, v in sma.items() if v}
    rsi = _rsi(c)
    if rsi is not None:
        f["rsi"] = round(rsi)
        f["rsi_note"] = "overbought (above 70)" if rsi > 70 else "oversold (below 30)" if rsi < 30 else "neutral"
    # trend
    s20, s50, s200 = sma[20], sma[50], sma[200]
    s20_prev = _sma(c[:-10], 20)
    if s50 and s200 and c[-1] > s50 > s200 and s20_prev and s20 > s20_prev:
        trend = "uptrend: price above the 50-day and 200-day averages, and the 20-day average is rising"
    elif s50 and s200 and c[-1] < s50 < s200 and s20_prev and s20 < s20_prev:
        trend = "downtrend: price below the 50-day and 200-day averages, and the 20-day average is falling"
    else:
        trend = "no clear trend: price is mixed around its main moving averages"
    f["trend"] = trend
    # moving-average crosses in the last 10 days
    for a, b, name in ((50, 200, "50-day average crossed {dir} the 200-day average ({kind})"),):
        for k in range(1, 11):
            if len(c) < b + k + 1:
                break
            now = _sma(c[:len(c) - k + 1], a) - _sma(c[:len(c) - k + 1], b)
            before = _sma(c[:len(c) - k], a) - _sma(c[:len(c) - k], b)
            if now > 0 >= before or now < 0 <= before:
                up = now > 0
                f["ma_cross"] = name.format(dir="above" if up else "below",
                                            kind="often called a golden cross" if up else "often called a death cross") \
                    + f", {k} day{'s' if k > 1 else ''} ago"
                break
    # squeeze: last 10 days' range vs normal
    r10 = max(r["h"] for r in rows[-10:]) - min(r["l"] for r in rows[-10:])
    r60 = [max(r["h"] for r in rows[i - 10:i]) - min(r["l"] for r in rows[i - 10:i]) for i in range(len(rows) - 60, len(rows))]
    if r60 and r10 < 0.6 * (sum(r60) / len(r60)):
        f["squeeze"] = "the last 10 days have been unusually tight; tight ranges often end with a big move (direction unknown)"
    # highs / lows
    for n in (30, 90, 365):
        if len(rows) > n:
            win = rows[-n - 1:-1]
            if y["h"] > max(r["h"] for r in win):
                f["new_high"] = f"highest price in {n} days"
            if y["l"] < min(r["l"] for r in win):
                f["new_low"] = f"lowest price in {n} days"
    since = _since(rows, y["c"], higher=chg >= 0)
    if since and (dt.date.fromisoformat(y["t"]) - dt.date.fromisoformat(since)).days >= 14:
        f["since"] = f"its {'highest' if chg >= 0 else 'lowest'} close since {_nice_date(since)}, {dt.date.fromisoformat(since).year}"
    # volume
    vols = [r["v"] for r in rows[-21:-1] if r["v"]]
    if y["v"] and len(vols) >= 10:
        f["volume_vs_avg"] = round(y["v"] / (sum(vols) / len(vols)), 1)
    # key levels
    lv = _levels(rows, atr)
    sup = sorted([l for l in lv if l["price"] < y["c"]], key=lambda l: -l["price"])[:2]
    res = sorted([l for l in lv if l["price"] > y["c"]], key=lambda l: l["price"])[:2]
    f["support"] = [money(l["price"]) for l in sup]
    f["resistance"] = [money(l["price"]) for l in res]
    f["_levels"] = {"support": [l["price"] for l in sup], "resistance": [l["price"] for l in res]}
    broke = []
    for l in lv:
        if p["c"] < l["price"] <= y["c"] and l["touches"] >= 2:
            broke.append(f"closed above {money(l['price'])}, a level that capped price {l['touches']} times before")
        if p["c"] > l["price"] >= y["c"] and l["touches"] >= 2:
            broke.append(f"closed below {money(l['price'])}, a level that held {l['touches']} times before")
    if broke:
        f["broke"] = broke[:2]
    # what to watch (conditional, never a forecast)
    watch = []
    if res:
        nxt = money(res[1]["price"]) if len(res) > 1 else None
        watch.append(f"a daily close above {money(res[0]['price'])} would break the nearest resistance"
                     + (f"; the next level above is {nxt}" if nxt else ""))
    if sup:
        nxt = money(sup[1]["price"]) if len(sup) > 1 else None
        watch.append(f"a daily close below {money(sup[0]['price'])} would lose the nearest support"
                     + (f"; the next level below is {nxt}" if nxt else ""))
    f["watch"] = watch
    # gold trades Monday-Friday: over the weekend the latest candle is Friday's
    f["stale"] = f["kind"] != "crypto" and (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).date() - dt.date.fromisoformat(y["t"])).days > 1
    f["_rows"] = rows
    return f


def facts_text(f: dict) -> str:
    """The facts as plain lines for the writer (no private _ fields)."""
    lines = [f"{f['asset']} ({f['symbol']}), daily candle for {f['day']} (UTC), data: {f['source']}"]
    if f.get("stale"):
        lines.append("NOTE: this market was closed after this day (weekend or holiday); it is the latest session.")
    lines += [f"close {f['close']}, {f['change']} on the day ({'up' if f['up'] else 'down'} {f['change_usd']})",
              f"open {f['open']}, high {f['high']}, low {f['low']}, range {f['range']} "
              f"({f['range_vs_normal']}x a normal day's range), closed near {f['closed_near']}"]
    for k in ("change_7d", "change_30d"):
        if k in f:
            lines.append(f"{k.replace('change_', '').replace('d', '-day')} change: {f[k]}")
    for k, v in f["ma"].items():
        lines.append(f"{k}: {v} (price is {'above' if f['above_ma'][k] else 'below'} it)")
    if "rsi" in f:
        lines.append(f"RSI (14-day): {f['rsi']}, {f['rsi_note']}")
    lines.append(f"trend: {f['trend']}")
    for k in ("ma_cross", "squeeze", "new_high", "new_low", "since"):
        if k in f:
            lines.append(f"{k.replace('_', ' ')}: {f[k]}")
    if "volume_vs_avg" in f:
        lines.append(f"volume: {f['volume_vs_avg']}x its 20-day average")
    lines.append(f"nearest support levels (below): {', '.join(f['support']) or 'none nearby'}")
    lines.append(f"nearest resistance levels (above): {', '.join(f['resistance']) or 'none nearby'}")
    for b in f.get("broke", []):
        lines.append(f"BREAK: {b}")
    for w in f["watch"]:
        lines.append(f"watch: {w}")
    return "\n".join(lines)
