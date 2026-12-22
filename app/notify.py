import asyncio
import json
import logging
import smtplib
from datetime import datetime
from email.mime.text import MIMEText

import httpx

from . import config

log = logging.getLogger("notify")


OUTBOX = config.DATA_DIR / "outbox.json"


async def _tg_post(text: str) -> bool:
    url = f"https://api.telegram.org/bot{config.TG_TOKEN}/sendMessage"
    payload = {"chat_id": config.TG_CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    timeout = httpx.Timeout(30, connect=8)
    for attempt in range(8):
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(url, json=payload)
            if r.status_code == 200:
                return True
            log.warning("telegram %s: %s", r.status_code, r.text[:300])
            if r.status_code == 400:
                payload.pop("parse_mode", None)
        except Exception as e:
            log.warning("telegram attempt %d: %s %s", attempt + 1, type(e).__name__, e)
        await asyncio.sleep(min(2 + attempt * 2, 10))
    return False


def _load_outbox() -> list:
    try:
        return json.loads(OUTBOX.read_text())
    except Exception:
        return []


def _save_outbox(items: list) -> None:
    OUTBOX.write_text(json.dumps(items[-50:], ensure_ascii=False))


async def flush_outbox() -> None:
    if not (config.TG_TOKEN and config.TG_CHAT_ID):
        return
    items = _load_outbox()
    if not items:
        return
    left = []
    for i, item in enumerate(items):
        if not await _tg_post(f"⏳ (задержано, {item['ts']})\n{item['text']}"):
            left = items[i:]
            break
    _save_outbox(left)


async def telegram(text: str) -> bool:
    if not (config.TG_TOKEN and config.TG_CHAT_ID):
        return False
    await flush_outbox()
    if await _tg_post(text):
        return True
    items = _load_outbox()
    items.append({"ts": datetime.now().strftime("%d.%m %H:%M"), "text": text})
    _save_outbox(items)
    return False


async def telegram_document(path, caption: str = "") -> bool:
    if not (config.TG_TOKEN and config.TG_CHAT_ID):
        return False
    url = f"https://api.telegram.org/bot{config.TG_TOKEN}/sendDocument"
    timeout = httpx.Timeout(120, connect=8)
    for attempt in range(6):
        try:
            with open(path, "rb") as f:
                async with httpx.AsyncClient(timeout=timeout) as c:
                    r = await c.post(url, data={"chat_id": config.TG_CHAT_ID, "caption": caption[:1000]}, files={"document": (path.name, f)})
            if r.status_code == 200:
                return True
            log.warning("telegram doc %s: %s", r.status_code, r.text[:300])
        except Exception as e:
            log.warning("telegram doc attempt %d: %s %s", attempt + 1, type(e).__name__, e)
        await asyncio.sleep(min(3 + attempt * 3, 15))
    return False


def email(subject: str, text: str) -> bool:
    if not (config.SMTP_HOST and config.MAIL_TO):
        return False
    msg = MIMEText(text, "html", "utf-8")
    msg["Subject"] = subject
    msg["From"] = config.SMTP_USER
    msg["To"] = config.MAIL_TO
    try:
        if config.SMTP_PORT == 465:
            s = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
        else:
            s = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
            s.starttls()
        with s:
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
        return True
    except Exception as e:
        log.warning("email error: %s", e)
        return False


async def send(text: str, subject: str = "Max Korzh tickets") -> None:
    log.info("NOTIFY: %s", text.replace("\n", " | "))
    ok_tg = await telegram(text)
    ok_mail = email(subject, text.replace("\n", "<br>"))
    if not (ok_tg or ok_mail):
        log.warning("no notification channel delivered the message")
