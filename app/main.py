import argparse
import asyncio
import html
import json
import logging
import random
import time
from datetime import datetime

from . import config, notify, snapshot
from .browser import Browser
from .sites import CHECKERS, Result

log = logging.getLogger("main")


def load_state() -> dict:
    try:
        return json.loads(config.STATE_FILE.read_text())
    except Exception:
        return {}


def save_state(state: dict) -> None:
    tmp = config.STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    tmp.replace(config.STATE_FILE)


def link(r: Result) -> str:
    return f'<a href="{html.escape(r.url)}">{html.escape(r.site)}</a>'


class BrowserManager:
    def __init__(self):
        self.b = None
        self.started = 0.0
        self.recycle_after = config.BROWSER_RECYCLE_SEC

    async def get(self):
        if self.b is not None and time.time() - self.started > self.recycle_after:
            await self.close()
        if self.b is None:
            b = Browser()
            await b.__aenter__()
            self.b = b
            self.started = time.time()
            self.recycle_after = config.BROWSER_RECYCLE_SEC * random.uniform(0.8, 1.2)
            log.info("browser started")
        return self.b

    async def close(self):
        if self.b is not None:
            try:
                await self.b.__aexit__(None, None, None)
            except Exception as e:
                log.warning("browser close: %s", e)
            self.b = None


async def run_round(sites, bm: BrowserManager, backoff: dict, force=False):
    results = []
    order = list(sites)
    random.shuffle(order)
    now = time.time()
    for name in order:
        until = backoff.get(name, {}).get("until", 0)
        if not force and until > now:
            log.info("%-12s backoff, ещё %.0f s", name, until - now)
            continue
        if not force and random.random() < config.SITE_SKIP_PROB:
            log.info("%-12s skip (random)", name)
            continue
        t0 = time.time()
        try:
            r = await asyncio.wait_for(CHECKERS[name](bm.get), timeout=180)
        except Exception as e:
            r = Result(name, "", ok=False, error=f"{type(e).__name__}: {e}")
            await bm.close()
        log.info("%-12s ok=%s floor=%s sale=%s hits=%s %s%s (%.1fs)", r.site, r.ok, r.floor, r.sale_open, r.hits,
                 r.details[:120], (" ERR " + r.error) if r.error else "", time.time() - t0)
        b = backoff.setdefault(name, {"level": 0, "until": 0})
        if r.ok:
            b["level"] = 0
            b["until"] = 0
        else:
            b["level"] = min(b["level"] + 1, 6)
            base = 120 if r.blocked else 30
            b["until"] = time.time() + base * (2 ** (b["level"] - 1)) * random.uniform(0.8, 1.3)
        results.append((name, r))
        await asyncio.sleep(random.uniform(0.5, 3))
    return results


async def process(results, state) -> list:
    now = time.time()
    to_snapshot = []
    for key, r in results:
        st = state.setdefault(key, {"floor": False, "sale_open": False, "fails": 0, "fail_alerted": False, "last_alert": 0})
        if not r.ok:
            st["fails"] += 1
            if st["fails"] >= config.FAILS_BEFORE_ALERT and not st["fail_alerted"] and not config.ONLY_FLOOR:
                await notify.send(f"⚠️ {link(r) if r.url else r.site}: {st['fails']} проверок подряд с ошибкой\n{html.escape(r.error)}")
                st["fail_alerted"] = True
            continue
        if st["fail_alerted"] and not config.ONLY_FLOOR:
            await notify.send(f"✅ {link(r)}: проверка снова работает")
        st["fails"] = 0
        st["fail_alerted"] = False

        if r.floor and (not st["floor"] or now - st["last_alert"] >= config.REMIND_EVERY):
            if r.headline:
                prefix = r.headline if not st["floor"] else f"🔔 {r.site}: всё ещё без SOLD OUT"
                body = "\n".join("• " + html.escape(h) for h in r.hits)
            else:
                prefix = "🔥🔥🔥 ТАНЦПОЛ В ПРОДАЖЕ!" if not st["floor"] else "🔔 Танцпол всё ещё в продаже"
                body = f"{link(r)}: {html.escape(', '.join(r.hits))}"
            await notify.send(f"{prefix}\n{body}\n{r.url}", subject="Max Korzh: билеты в продаже!")
            st["last_alert"] = now
            to_snapshot.append(r)
        elif not r.floor and st["floor"] and not config.ONLY_FLOOR:
            await notify.send(f"❌ {link(r)}: танцпол снова недоступен")
        if r.sale_open and not r.floor and not st.get("sale_notified") and not config.ONLY_FLOOR:
            await notify.send(f"ℹ️ {link(r)}: появились билеты, но не на танцпол\n{html.escape(r.details[:400])}")
            st["sale_notified"] = True
        st["floor"] = r.floor
        st["sale_open"] = r.sale_open
        st["last_ok"] = datetime.now().isoformat(timespec="seconds")
    return to_snapshot


async def snapshot_and_send(bm: BrowserManager, r: Result) -> None:
    try:
        files = await asyncio.wait_for(snapshot.take(await bm.get(), r.site, r.url), timeout=150)
    except Exception as e:
        log.warning("snapshot error: %s", e)
        return
    doc = files.get("pdf") or files.get("png") or files.get("html")
    if doc:
        await notify.telegram_document(doc, f"{r.site}: {', '.join(r.hits)} — снимок страницы {datetime.now():%d.%m %H:%M:%S}")


def summary(results) -> str:
    lines = []
    for _, r in results:
        if not r.ok:
            lines.append(f"• {r.site}: ошибка — {html.escape(r.error)}")
        elif r.floor:
            lines.append(f"• {r.site}: 🔥 танцпол есть ({html.escape(', '.join(r.hits))})")
        else:
            lines.append(f"• {r.site}: танцпола нет — {html.escape(r.details[:120])}")
    return "\n".join(lines)


def next_delay() -> float:
    delay = config.INTERVAL + random.choice((-1, 1)) * random.uniform(config.JITTER_MIN, config.JITTER_MAX)
    return max(delay, 15)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--test-notify", action="store_true")
    ap.add_argument("--test-snapshot", metavar="SITE")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.test_notify:
        await notify.send("✅ Тестовое сообщение от монитора билетов Max Korzh")
        return

    bm = BrowserManager()
    try:
        if args.test_snapshot:
            urls = {"maxkorzh.asia": config.OFFICIAL["url"], "iticket": config.ITICKET["url"], "fanaticka": config.FANATICKA["url"], "passo": config.PASSO["url"], "fridayticket": config.FRIDAY["url"]}
            files = await snapshot.take(await bm.get(), args.test_snapshot, urls[args.test_snapshot])
            print({k: str(v) for k, v in files.items()})
            return

        if args.once:
            results = await run_round(config.ENABLED_SITES, bm, {}, force=True)
            print(summary(results))
            return

        state = load_state()
        backoff = {}
        first = True
        last_heartbeat = state.get("_heartbeat", 0)
        rounds = 0
        while True:
            if not first and random.random() < config.ROUND_SKIP_PROB:
                log.info("round skipped (random)")
            else:
                results = await run_round(config.ENABLED_SITES, bm, backoff)
                rounds += 1
                await notify.flush_outbox()
                for r in await process(results, state):
                    await snapshot_and_send(bm, r)
                if first and not config.ONLY_FLOOR:
                    await notify.send("🤖 Мониторинг билетов Max Korzh запущен\n" + summary(results))
                elif time.time() - last_heartbeat > 24 * 3600 and not config.ONLY_FLOOR:
                    await notify.send(f"💤 Мониторинг жив, проверок с запуска: {rounds}\n" + summary(results))
                    last_heartbeat = time.time()
                first = False
                state["_heartbeat"] = last_heartbeat or time.time()
                last_heartbeat = state["_heartbeat"]
                save_state(state)
            delay = next_delay()
            log.info("next round in %.0f s", delay)
            await asyncio.sleep(delay)
    finally:
        await bm.close()


if __name__ == "__main__":
    asyncio.run(main())
