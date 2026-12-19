"""Yesterday's headlines for each asset from free RSS feeds (Google News search + crypto news sites).
Only headlines and sources go to the writer: the script may say what was reported, never invent news."""
from __future__ import annotations

import datetime as dt
import email.utils
import re
import xml.etree.ElementTree as ET

import requests

from .common import log

# listings, price-prediction bait and market-data pages are not news
JUNK = re.compile(r"price prediction|predictions? market|live chart|market ?cap|price at \w+ \d|price today|"
                  r"price, |\(\w+\) - \$|bold claim|to the moon|\bhow to buy\b|\bbest .* to buy\b", re.I)
UA = {"User-Agent": "Mozilla/5.0 (market-recap-autopilot; news)"}
CRYPTO_FEEDS = ["https://www.coindesk.com/arc/outboundfeeds/rss/", "https://cointelegraph.com/rss",
                "https://decrypt.co/feed"]


def _items(url: str) -> list[dict]:
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:  # noqa: BLE001
        log(f"News feed skipped ({url.split('/')[2]}): {str(e)[:80]}")
        return []
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        when = it.findtext("pubDate") or ""
        src = it.find("source")
        source = (src.text if src is not None and src.text else url.split("/")[2].replace("www.", ""))
        try:
            t = email.utils.parsedate_to_datetime(when).astimezone(dt.timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        title = re.sub(r"\s+-\s+[^-]{2,60}$", "", title) if " - " in title and src is not None else title
        out.append({"title": title, "source": source.strip(), "time": t})
    return out


def headlines(asset: dict, hours: int = 36, limit: int = 10) -> list[dict]:
    q = asset.get("news_query") or asset["name"]
    urls = [f"https://news.google.com/rss/search?q={requests.utils.quote(q)}+when:2d&hl=en-US&gl=US&ceid=US:en"]
    if asset.get("kind", "crypto") == "crypto":
        urls += CRYPTO_FEEDS
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    words = [w.lower() for w in asset.get("news_words", [asset["name"], asset["symbol"]])]
    seen, out = set(), []
    for url in urls:
        for it in _items(url):
            if it["time"] < since:
                continue
            if not any(re.search(rf"\b{re.escape(w)}\b", it["title"].lower()) for w in words) or JUNK.search(it["title"]):
                continue
            key = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:60]
            if key in seen:
                continue
            seen.add(key)
            out.append(it)
    out.sort(key=lambda x: x["time"], reverse=True)
    log(f"{asset['name']}: {len(out)} headlines from the last {hours} h")
    return out[:limit]


def as_text(items: list[dict]) -> str:
    return "\n".join(f"- {i['title']} ({i['source']}, {i['time']:%d %b %H:%M} UTC)" for i in items) or "- (no headlines found)"
