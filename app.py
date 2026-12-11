"""Square Trader Gold Intelligence: monitor, daily report and connection test."""
import argparse
import datetime as dt
import json
import logging
import os
import time
from pathlib import Path

import requests


def _load_dotenv(path=".env"):
    """Read KEY=value lines from .env (used on your PC; GitHub uses Secrets instead)."""
    try:
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))
    except FileNotFoundError:
        pass


_load_dotenv()

from analysis_engine import analyze_story
from notify import notify_alert, notify_text
from sources import collect_all, relevant, source_jobs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("square-trader")

UTC = dt.timezone.utc
PKT = dt.timezone(dt.timedelta(hours=5))  # Pakistan has no daylight saving


def env_int(name, default):
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


STATE_FILE = Path(os.getenv("STATE_FILE") or "data/state.json")
EVENTS_FILE = Path(os.getenv("EVENTS_FILE") or "data/events.jsonl")
MIN_SCORE = env_int("MIN_SCORE", 3)            # relevance needed to be considered at all
MAX_STORIES = env_int("MAX_STORIES_PER_RUN", 8)
MAX_AI_CALLS = env_int("MAX_AI_CALLS_PER_RUN", 4)   # caps Claude cost per run
AI_MIN_SCORE = env_int("AI_MIN_SCORE", 4)       # weaker stories use free rules mode
MAX_ALERTS = env_int("MAX_ALERTS_PER_RUN", 4)
MAX_AGE_HOURS = env_int("MAX_AGE_HOURS", 12)    # never alert on stale news
KEEP_DAYS = env_int("KEEP_EVENT_DAYS", 90)
ALERT_LEVELS = {x.strip() for x in (os.getenv("ALERT_LEVELS") or "high,critical").split(",")}
# PC fast mode: the PC shares its state with GitHub every SYNC_MINUTES. While the PC's
# heartbeat is fresher than PC_ACTIVE_MINUTES, GitHub's scheduled checks step aside.
SYNC_WITH_GITHUB = os.getenv("SYNC_WITH_GITHUB", "").strip() == "1"
SYNC_MINUTES = env_int("SYNC_MINUTES", 5)
PC_ACTIVE_MINUTES = env_int("PC_ACTIVE_MINUTES", 12)
SIG_RANK = {"critical": 3, "high": 2, "medium": 1, "low": 0}


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"seen": [], "last_daily_report_date": ""}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state["seen"] = state.get("seen", [])[-5000:]
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def load_events():
    events = []
    if EVENTS_FILE.exists():
        for line in EVENTS_FILE.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except Exception:
                pass
    return events


def save_events(events):
    cutoff = (dt.datetime.now(UTC) - dt.timedelta(days=KEEP_DAYS)).isoformat()
    events = [e for e in events if e.get("analyzed_at", "") >= cutoff]
    EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    EVENTS_FILE.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")


def age_hours(iso):
    if not iso:
        return 0.0
    try:
        return (dt.datetime.now(UTC) - dt.datetime.fromisoformat(iso)).total_seconds() / 3600
    except Exception:
        return 0.0


def gold_snapshot():
    """Best-effort XAUUSD price from Stooq's free CSV quote, logged with each event so
    predictions can later be checked against what price actually did."""
    try:
        r = requests.get("https://stooq.com/q/l/?s=xauusd&f=sd2t2c&h&e=csv", timeout=15)
        return float(r.text.strip().splitlines()[1].split(",")[-1])
    except Exception as exc:
        log.info("Gold price snapshot unavailable: %s", exc)
        return None


def pc_is_active(state):
    hb = state.get("pc_heartbeat")
    return bool(hb) and age_hours(hb) * 60 <= PC_ACTIVE_MINUTES


def run_monitor(state):
    if pc_is_active(state):
        log.info("PC fast mode is running, so this scheduled check steps aside.")
        return
    process(collect_all(MIN_SCORE), state)


def process(stories, state):
    first_run = not state.get("seen")
    seen = set(state.get("seen", []))
    fresh = [s for s in stories if s["id"] not in seen]
    state["seen"] = state.get("seen", []) + [s["id"] for s in fresh]
    log.info("Relevant: %d, new: %d", len(stories), len(fresh))
    if first_run:
        log.info("First run: marked %d existing stories as seen without alerting.", len(fresh))
        return

    candidates = sorted((s for s in fresh if age_hours(s["published_at"]) <= MAX_AGE_HOURS),
                        key=lambda s: s["score"], reverse=True)[:MAX_STORIES]
    if not candidates:
        return

    price = gold_snapshot()
    events, ai_left, alerts = load_events(), MAX_AI_CALLS, 0
    for story in candidates:
        use_ai = ai_left > 0 and story["score"] >= AI_MIN_SCORE
        if use_ai:
            ai_left -= 1
        result, mode = analyze_story(story, use_ai)
        result["_published_at"] = story["published_at"]
        alerted = False
        if result["significance"] in ALERT_LEVELS and alerts < MAX_ALERTS:
            alerted = notify_alert(result)
            alerts += int(alerted)
        events.append({
            "analyzed_at": dt.datetime.now(UTC).isoformat(), "id": story["id"],
            "headline": result.get("headline") or story["title"], "publisher": story["publisher"],
            "url": story["url"], "published_at": story["published_at"], "score": story["score"],
            "mode": mode, "significance": result["significance"],
            "gold_direction": result.get("gold_direction"), "dxy_direction": result.get("dxy_direction"),
            "confidence": result.get("confidence"), "xauusd_at_analysis": price, "alerted": alerted,
        })
    save_events(events)
    log.info("Analyzed %d stories, sent %d alerts.", len(candidates), alerts)


def run_daily(state):
    events = [e for e in load_events() if age_hours(e.get("analyzed_at", "")) <= 24]
    title = f"🟡 Daily Gold Intelligence · {dt.datetime.now(PKT):%d %b %Y} · 7:00 AM PKT"
    if not events:
        body = ("No gold/USD-relevant headlines passed the filter in the last 24 hours.\n"
                "Check today's economic calendar for scheduled releases.")
        notify_text(title, body, body)
    else:
        def tally(key):
            vals = [e.get(key) for e in events]
            return (f"{vals.count('bullish')} bullish / {vals.count('bearish')} bearish / "
                    f"{len(vals) - vals.count('bullish') - vals.count('bearish')} neutral-unknown")
        prices = [e["xauusd_at_analysis"] for e in events if e.get("xauusd_at_analysis")]
        header = [f"{len(events)} relevant headlines analysed in the last 24h.",
                  f"Gold: {tally('gold_direction')}", f"DXY: {tally('dxy_direction')}"]
        if prices:
            header.append(f"Latest XAUUSD snapshot: {prices[-1]:,.2f}")
        header.append("_Tally of headline assessments, not a forecast._\n")
        top = sorted(events, key=lambda e: (SIG_RANK.get(e.get("significance"), 0), e.get("score", 0)),
                     reverse=True)[:10]
        d_lines, p_lines = list(header), [h.replace("_", "") for h in header]
        for e in top:
            g, x = e.get("gold_direction", "unknown"), e.get("dxy_direction", "unknown")
            head = str(e.get("headline", "")).replace("[", "(").replace("]", ")")
            icon = "🟢" if g == "bullish" else "🔴" if g == "bearish" else "⚪"
            d_lines.append(f"{icon} **Gold {g}** · DXY {x} · {e.get('significance')}\n"
                           f"[{head}]({e.get('url')}) — {e.get('publisher')}\n")
            p_lines.append(f"- Gold {g.upper()} / DXY {x.upper()} ({e.get('significance')}): "
                           f"{head} — {e.get('publisher')} {e.get('url')}")
        notify_text(title, "\n".join(d_lines), "\n".join(p_lines))
    state["last_daily_report_date"] = dt.datetime.now(PKT).date().isoformat()


def run_loop():
    """Nonstop mode: checks one source every LOOP_INTERVAL_SECONDS, rotating through all sources.
    On a server it also sends the 7:00 AM PKT report. On your PC (SYNC_WITH_GITHUB=1) it shares
    state with GitHub so the schedule takes over automatically when the PC is off."""
    interval = max(15, env_int("LOOP_INTERVAL_SECONDS", 30))
    jobs = source_jobs()
    state = load_state()
    last_sync = 0.0
    if SYNC_WITH_GITHUB:
        from sync import sync
        merged = sync(STATE_FILE, EVENTS_FILE, dt.datetime.now(UTC).isoformat())
        state, last_sync = (merged or state), time.time()
    if not state.get("seen"):
        process(collect_all(MIN_SCORE), state)  # first start: record current headlines silently
        save_state(state)
    log.info("Nonstop mode: one source every %ss, %d sources in rotation.", interval, len(jobs))
    i = 0
    while True:
        if SYNC_WITH_GITHUB and time.time() - last_sync >= SYNC_MINUTES * 60:
            merged = sync(STATE_FILE, EVENTS_FILE, dt.datetime.now(UTC).isoformat())
            if merged is not None:
                state = merged
            last_sync = time.time()
        name, job = jobs[i % len(jobs)]
        i += 1
        try:
            process(relevant(job(), MIN_SCORE), state)
        except Exception as exc:
            log.warning("Source %s failed: %s", name, exc)
        now = dt.datetime.now(PKT)
        # On the PC, GitHub sends the daily report, so it isn't sent twice.
        if not SYNC_WITH_GITHUB and now.hour == 7 and state.get("last_daily_report_date") != now.date().isoformat():
            try:
                run_daily(state)
            except Exception as exc:
                log.error("Daily report failed: %s", exc)
        save_state(state)
        time.sleep(interval)


def run_test():
    notify_text("✅ Square Trader Gold Intelligence connected",
                "Test message. Important gold/USD alerts and the daily 7:00 AM PKT report will arrive here.",
                "Test message. Important gold/USD alerts and the daily 7:00 AM PKT report will arrive here.")
    sample = {"title": "[SAMPLE, not real news] Fed signals rate cuts as Treasury yields fall; gold rises",
              "summary": "Example alert so you can see the format.", "url": "https://www.federalreserve.gov/",
              "publisher": "Sample", "source_type": "media", "score": 9,
              "matched": ["fed", "rate cuts", "treasury yields", "gold"]}
    result, _ = analyze_story(sample, use_ai=False)
    notify_alert(result)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["monitor", "daily", "test", "loop"], default="monitor")
    p.add_argument("--daily", action="store_true", help="alias for --mode daily")
    p.add_argument("--once", action="store_true", help="alias for --mode monitor")
    args = p.parse_args()
    mode = "daily" if args.daily else args.mode
    if mode == "test":
        run_test()
        return
    if mode == "loop":
        run_loop()
        return
    state = load_state()
    run_daily(state) if mode == "daily" else run_monitor(state)
    save_state(state)


if __name__ == "__main__":
    main()
