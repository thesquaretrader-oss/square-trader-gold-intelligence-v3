"""Delivery: Discord webhook (recommended, free) and optional WhatsApp."""
import logging
import os
import time

import requests

from analysis_engine import format_analysis
from whatsapp import send_whatsapp, whatsapp_configured

log = logging.getLogger(__name__)
GREEN, RED, GREY, GOLD = 0x2ECC71, 0xE74C3C, 0x95A5A6, 0xD4AF37
ICON = {"bullish": "🟢", "bearish": "🔴", "neutral": "⚪", "unknown": "⚪"}
FOOTER = "Square Trader Gold Intelligence · research, not a trade signal"


def _webhook():
    return os.getenv("DISCORD_WEBHOOK_URL", "").strip()


def _post_discord(payload):
    for _ in range(3):
        try:
            r = requests.post(_webhook(), json=payload, timeout=20)
        except Exception as exc:
            log.error("Discord request failed: %s", exc)
            return False
        if r.status_code == 429:  # rate-limited: wait as Discord asks, then retry
            try:
                wait = float(r.json().get("retry_after", 2))
            except Exception:
                wait = 2
            time.sleep(min(wait, 30))
            continue
        if r.status_code >= 400:
            log.error("Discord error %s: %s", r.status_code, r.text[:500])
            return False
        time.sleep(1)  # stay well under webhook rate limits
        return True
    return False


def _field(name, value, inline=False):
    return {"name": name, "value": (str(value or "").strip() or "—")[:1024], "inline": inline}


def _bullets(items):
    return "\n".join(f"• {x}" for x in items if x) or "—"


def discord_alert_payload(result):
    gold = result.get("gold_direction", "unknown")
    dxy = result.get("dxy_direction", "unknown")
    sig = result.get("significance", "medium")
    src = next((s for s in result.get("sources", []) if s.get("url")), {})
    embed = {
        "title": str(result.get("headline") or "Gold intelligence update")[:256],
        "color": GREEN if gold == "bullish" else RED if gold == "bearish" else GREY,
        "fields": [
            _field(f"{ICON.get(gold, '⚪')} Gold (XAUUSD): {gold.upper()}", result.get("gold_reason")),
            _field(f"{ICON.get(dxy, '⚪')} DXY: {dxy.upper()}", result.get("dxy_reason")),
            _field("Significance", sig.upper(), True),
            _field("Confidence", result.get("confidence", "low"), True),
            _field("Verification", result.get("verification", "unknown"), True),
            _field("🟢 Bullish factors (gold)", _bullets(result.get("bullish_factors", [])) if result.get("bullish_factors") else "None in this story", True),
            _field("🔴 Bearish factors (gold)", _bullets(result.get("bearish_factors", [])) if result.get("bearish_factors") else "None in this story", True),
            _field("What to watch", _bullets(result.get("what_to_watch", []))),
        ],
        "footer": {"text": f"{src.get('publisher') or 'Source'} · {FOOTER}"[:2048]},
    }
    summary = str(result.get("summary") or "").strip()
    if summary:
        embed["description"] = summary[:1500]
    if str(src.get("url", "")).startswith("http"):
        embed["url"] = src["url"]
    if result.get("_published_at"):
        embed["timestamp"] = result["_published_at"]
    payload = {"username": "Square Trader Gold Intel", "embeds": [embed]}
    if sig == "critical":
        payload["content"] = "🚨 **CRITICAL gold / USD development**"
    return payload


def notify_alert(result):
    sent = False
    if _webhook():
        sent = _post_discord(discord_alert_payload(result)) or sent
    if whatsapp_configured():
        sent = send_whatsapp(format_analysis(result)) or sent
    if not (_webhook() or whatsapp_configured()):
        print("\n--- ALERT (no channel configured) ---\n" + format_analysis(result) + "\n---\n")
    return sent


def _chunks(text, size=3900):
    out, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > size:
            out.append(cur)
            cur = ""
        cur += line[:size] + "\n"
    if cur.strip():
        out.append(cur)
    return out


def notify_text(title, discord_body, plain_body, color=GOLD):
    sent = False
    if _webhook():
        for i, part in enumerate(_chunks(discord_body)):
            embed = {"title": title if i == 0 else f"{title} (cont.)", "description": part,
                     "color": color, "footer": {"text": FOOTER}}
            sent = _post_discord({"username": "Square Trader Gold Intel", "embeds": [embed]}) or sent
    if whatsapp_configured():
        sent = send_whatsapp(f"{title}\n\n{plain_body}") or sent
    if not (_webhook() or whatsapp_configured()):
        print(f"\n--- {title} (no channel configured) ---\n{plain_body}\n---\n")
    return sent
