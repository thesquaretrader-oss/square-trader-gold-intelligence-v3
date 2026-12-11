"""WhatsApp Cloud API sender (optional; Meta setup and per-conversation charges apply)."""
import logging
import os

import requests

log = logging.getLogger(__name__)


def whatsapp_configured():
    return all(os.getenv(k, "").strip() for k in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_TO"))


def send_whatsapp(message):
    if not whatsapp_configured():
        return False
    url = f"https://graph.facebook.com/v21.0/{os.getenv('WHATSAPP_PHONE_NUMBER_ID').strip()}/messages"
    payload = {"messaging_product": "whatsapp", "to": os.getenv("WHATSAPP_TO").strip(), "type": "text",
               "text": {"preview_url": True, "body": message[:4000]}}
    try:
        r = requests.post(url, json=payload, timeout=25,
                          headers={"Authorization": f"Bearer {os.getenv('WHATSAPP_TOKEN').strip()}"})
        if r.status_code >= 400:
            # Free-form text is rejected outside the 24h customer-service window; that needs a template.
            log.error("WhatsApp API error %s: %s", r.status_code, r.text[:500])
            return False
        return True
    except Exception as exc:
        log.error("WhatsApp send failed: %s", exc)
        return False
