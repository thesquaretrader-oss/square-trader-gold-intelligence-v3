"""News collection: official RSS feeds, Google News RSS and GDELT, with relevance scoring."""
import datetime as dt
import hashlib
import logging
import re
from urllib.parse import quote_plus

import feedparser
import requests
from dateutil import parser as dateparser

log = logging.getLogger(__name__)
TIMEOUT = 20
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SquareTraderGoldIntelligence/2.0)"}

# Primary sources. A feed that fails is logged and skipped; the run continues.
OFFICIAL_FEEDS = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("US Treasury", "https://home.treasury.gov/news/press-releases/feed"),
    ("BLS", "https://www.bls.gov/feed/news_release.rss"),
    ("BEA", "https://www.bea.gov/news/blog/rss.xml"),
]

# Free media coverage via Google News RSS (last 24h per query).
GOOGLE_NEWS_QUERIES = [
    "gold price",
    '"federal reserve"',
    '"dollar index" OR DXY',
    '"treasury yields"',
    '"central bank" gold',
]

# Weighted relevance terms, matched on whole words (so "war" no longer matches
# "software" and "fed" no longer matches "federal").
TERM_WEIGHTS = {
    3: [r"gold", r"bullion", r"xau(?:usd)?", r"precious metals?"],
    2: [r"federal reserve", r"fed", r"fomc", r"powell", r"rate (?:cut|hike)s?",
        r"interest rates?", r"inflation", r"cpi", r"pce", r"non-?farm", r"payrolls?",
        r"nfp", r"jobless claims", r"unemployment rate", r"treasury yields?",
        r"real yields?", r"dollar index", r"dxy", r"u\.?s\.? dollar", r"greenback"],
    1: [r"sanctions?", r"tariffs?", r"war", r"ceasefire", r"missiles?", r"invasion",
        r"escalat\w*", r"geopolitic\w*", r"central banks?", r"opec", r"oil prices?",
        r"iran", r"israel", r"ukraine", r"russia", r"china", r"safe[- ]haven",
        r"recession", r"gdp"],
}
_PATTERNS = [(w, re.compile(rf"\b{t}\b", re.I)) for w, terms in TERM_WEIGHTS.items() for t in terms]


def relevance(text):
    score, matched = 0, []
    for weight, pattern in _PATTERNS:
        m = pattern.search(text)
        if m:
            score += weight
            matched.append(m.group(0).lower())
    return score, matched


def _clean(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def _iso(value):
    """Normalise any date string to UTC ISO-8601 so sorting and age checks work."""
    if not value:
        return ""
    try:
        d = dateparser.parse(value)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc).isoformat()
    except Exception:
        return ""


def _key(title, url):
    """ID from the normalised headline, so the same story from two feeds is one story."""
    norm = re.sub(r"[^a-z0-9 ]", "", (title or "").lower())
    norm = re.sub(r"\s+", " ", norm).strip()[:90]
    return hashlib.sha256((norm or url).encode("utf-8")).hexdigest()[:20]


def _story(title, summary, url, publisher, source_type, published):
    title, summary = _clean(title), _clean(summary)
    score, matched = relevance(f"{title} {summary}")
    if source_type == "official" and score >= 2:
        score += 2
    return {
        "id": _key(title, url), "title": title, "summary": summary[:1500], "url": url,
        "publisher": publisher, "source_type": source_type,
        "published_at": _iso(published), "score": score, "matched": matched,
    }


def _fetch_feed(url):
    # requests gives us a timeout; feedparser alone can hang a run.
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return feedparser.parse(r.content)


def collect_official():
    stories = []
    for publisher, url in OFFICIAL_FEEDS:
        try:
            for e in _fetch_feed(url).entries[:30]:
                stories.append(_story(e.get("title", ""), e.get("summary", ""), e.get("link", ""),
                                      publisher, "official", e.get("published") or e.get("updated", "")))
        except Exception as exc:
            log.warning("Official feed failed (%s): %s", publisher, exc)
    return stories


def collect_google_news():
    stories = []
    for q in GOOGLE_NEWS_QUERIES:
        url = f"https://news.google.com/rss/search?q={quote_plus(q + ' when:1d')}&hl=en-US&gl=US&ceid=US:en"
        try:
            for e in _fetch_feed(url).entries[:25]:
                publisher = (e.get("source") or {}).get("title") or "Google News"
                title = e.get("title", "")
                if title.endswith(" - " + publisher):
                    title = title[: -len(publisher) - 3]
                stories.append(_story(title, "", e.get("link", ""), publisher, "media", e.get("published", "")))
        except Exception as exc:
            log.warning("Google News query failed (%s): %s", q, exc)
    return stories


def collect_gdelt():
    params = {
        "query": '(gold OR bullion OR "Federal Reserve" OR "dollar index" OR "Treasury yields" OR inflation) sourcelang:english',
        "mode": "ArtList", "format": "json", "sort": "DateDesc", "maxrecords": 75, "timespan": "6h",
    }
    stories = []
    try:
        r = requests.get("https://api.gdeltproject.org/api/v2/doc/doc", params=params,
                         timeout=TIMEOUT, headers=HEADERS)
        r.raise_for_status()
        for item in r.json().get("articles", []):
            if item.get("title") and item.get("url"):
                stories.append(_story(item["title"], "", item["url"],
                                      item.get("domain", "GDELT-indexed source"), "media",
                                      item.get("seendate", "")))
    except Exception as exc:  # GDELT sometimes returns plain-text errors or rate-limits
        log.warning("GDELT query failed: %s", exc)
    return stories


def _official_one(publisher, url):
    return [_story(e.get("title", ""), e.get("summary", ""), e.get("link", ""), publisher, "official",
                   e.get("published") or e.get("updated", "")) for e in _fetch_feed(url).entries[:30]]


def _google_one(q):
    url = f"https://news.google.com/rss/search?q={quote_plus(q + ' when:1d')}&hl=en-US&gl=US&ceid=US:en"
    out = []
    for e in _fetch_feed(url).entries[:25]:
        publisher = (e.get("source") or {}).get("title") or "Google News"
        title = e.get("title", "")
        if title.endswith(" - " + publisher):
            title = title[: -len(publisher) - 3]
        out.append(_story(title, "", e.get("link", ""), publisher, "media", e.get("published", "")))
    return out


def source_jobs():
    """One small job per source, for the nonstop loop to rotate through, so each
    website is visited only every few minutes even when the loop runs every 30s."""
    jobs = [(f"official:{p}", (lambda p=p, u=u: _official_one(p, u))) for p, u in OFFICIAL_FEEDS]
    jobs += [(f"google:{q}", (lambda q=q: _google_one(q))) for q in GOOGLE_NEWS_QUERIES]
    jobs.append(("gdelt", collect_gdelt))
    return jobs


def relevant(stories, min_score=3):
    merged = {}
    for s in stories:
        if s["score"] < min_score:
            continue
        current = merged.get(s["id"])
        if current is None or (s["source_type"] == "official" and current["source_type"] != "official"):
            merged[s["id"]] = s
    return sorted(merged.values(), key=lambda s: s["published_at"] or "", reverse=True)


def collect_all(min_score=3):
    merged = {}
    for s in collect_official() + collect_google_news() + collect_gdelt():
        if s["score"] < min_score:
            continue
        current = merged.get(s["id"])
        if current is None or (s["source_type"] == "official" and current["source_type"] != "official"):
            merged[s["id"]] = s
    log.info("Relevant stories after filtering: %d", len(merged))
    return sorted(merged.values(), key=lambda s: s["published_at"] or "", reverse=True)
