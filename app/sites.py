import asyncio
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field

import httpx

from . import config
from .browser import is_challenge, solve_turnstile

log = logging.getLogger("sites")


@dataclass
class Result:
    site: str
    url: str
    ok: bool = True
    floor: bool = False
    sale_open: bool = False
    details: str = ""
    error: str = ""
    blocked: bool = False
    headline: str = ""
    hits: list = field(default_factory=list)


def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def name_of(d: dict) -> str:
    for k in ("name", "Name", "title", "Title", "categoryName", "CategoryName", "sectorName", "SectorName", "label", "Label", "blockName", "BlockName"):
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


SOLD_KEYS = ("soldout", "issoldout", "sold_out", "is_sold_out", "notavailable", "isnotavailable", "disabled", "isdisabled")
AVAIL_KEYS = ("available", "isavailable", "has_available_tickets", "hasavailabletickets", "availablecount", "available_count",
              "availableseatcount", "remaining", "remainingcount", "freecount", "free", "stock", "quota", "onsale", "isonsale")


def looks_available(d: dict):
    lk = {k.lower(): v for k, v in d.items()}
    for k in SOLD_KEYS:
        if k in lk and isinstance(lk[k], bool):
            return not lk[k]
    for k in AVAIL_KEYS:
        if k in lk:
            v = lk[k]
            if isinstance(v, bool):
                return v
            if isinstance(v, (int, float)):
                return v > 0
    if "count" in lk and "sold" in lk and isinstance(lk["count"], (int, float)) and isinstance(lk["sold"], (int, float)):
        return lk["count"] - lk["sold"] > 0
    status = lk.get("status")
    if isinstance(status, str):
        s = status.lower()
        if any(x in s for x in ("sold", "tüken", "tuken", "closed", "unavailable")):
            return False
        if any(x in s for x in ("available", "onsale", "on_sale", "active", "open")):
            return True
    return None


def http_client(headers=None):
    return httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": config.UA, "Accept-Language": "en-US,en;q=0.9", **(headers or {})})


_iticket_scheme = {"ts": 0.0, "data": None}


async def check_iticket(get_browser) -> Result:
    c = config.ITICKET
    res = Result("iticket", c["url"])
    base = f"https://manifest.iticket.com.tr/en/{c['event_id']}/{c['session_id']}"
    h = {"x-client": "web", "Origin": "https://map.iticket.com.tr", "Referer": "https://map.iticket.com.tr/", "Accept": "*/*"}
    scheme = _iticket_scheme["data"]
    tickets = None
    status = 0
    try:
        async with http_client(headers=h) as cl:
            if scheme is None or time.time() - _iticket_scheme["ts"] > 3600:
                r = await cl.get(base)
                manifest = r.json() if r.status_code == 200 else None
                if manifest and manifest.get("scheme_url"):
                    await asyncio.sleep(random.uniform(0.3, 1.0))
                    r = await cl.get(manifest["scheme_url"], params={"includes[]": "sectors"})
                    if r.status_code == 200:
                        scheme = r.json()
                        _iticket_scheme.update(ts=time.time(), data=scheme)
                await asyncio.sleep(random.uniform(0.3, 1.0))
            r = await cl.get(base + "/tickets?includes[]=variations&includes[]=requirements&includes[]=seats")
            status = r.status_code
            tickets = r.json() if r.status_code == 200 else None
    except Exception as e:
        log.info("iticket http failed: %s", e)

    if status in (403, 429):
        res.ok = False
        res.blocked = True
        res.error = f"http {status} (лимит/очередь)"
        return res
    if status == 404:
        res.details = "в продаже: ничего (404 no_availability)"
        return res
    if tickets is None and (status == 0 or status >= 500):
        log.info("iticket: falling back to browser")
        tickets, scheme2 = await iticket_via_browser(await get_browser(), c["url"])
        scheme = scheme or scheme2
    if tickets is None:
        res.ok = False
        res.error = "не удалось получить данные (очередь/блок)"
        return res

    names = {}
    floor_ids = set(c["floor_ids"])
    for s in (scheme or {}).get("sectors", []):
        names[s["id"]] = s.get("name", "")
        if config.FLOOR_RE.search(s.get("name", "")):
            floor_ids.add(s["id"])

    available = {v["sector_id"] for v in tickets.get("variations", []) if "sector_id" in v}
    hits = sorted(names.get(i, str(i)) for i in available & floor_ids)
    for pc in (tickets.get("price_categories") or {}).values():
        if config.FLOOR_RE.search(pc.get("name", "")) and pc.get("has_available_tickets"):
            hits.append(pc["name"])
    res.hits = sorted(set(hits))
    res.floor = bool(res.hits)
    res.sale_open = bool(available)
    res.details = "в продаже: " + (", ".join(sorted(names.get(i, str(i)) for i in available)) or "ничего")
    return res


async def iticket_via_browser(browser, url):
    page = await browser.new_page()
    got = {}

    async def on_resp(r):
        if "manifest.iticket.com.tr" in r.url:
            try:
                if "/tickets" in r.url:
                    got["tickets"] = await r.json()
                elif "/scheme/" in r.url:
                    got["scheme"] = await r.json()
            except Exception:
                pass

    handler = lambda r: asyncio.ensure_future(on_resp(r))
    page.context.on("response", handler)
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=90000)
        for _ in range(20):
            if "tickets" in got:
                break
            await asyncio.sleep(3)
    except Exception as e:
        log.info("iticket browser error: %s", e)
    finally:
        page.context.remove_listener("response", handler)
        await page.close()
    return got.get("tickets"), got.get("scheme")


async def check_fanaticka(get_browser) -> Result:
    c = config.FANATICKA
    res = Result("fanaticka", c["url"])
    try:
        async with http_client(headers={"Origin": "https://fanaticka.tr", "Referer": "https://fanaticka.tr/"}) as cl:
            r = await cl.get(c["api"])
        if r.status_code in (403, 429):
            res.ok = False
            res.blocked = True
            res.error = f"http {r.status_code}"
            return res
        d = r.json()
    except Exception as e:
        res.ok = False
        res.error = f"api error: {e}"
        return res
    if d.get("NotAvailableForPurchase"):
        res.details = d.get("NotAvailableForPurchaseReason") or "недоступно"
        return res
    res.sale_open = True
    sectors = d.get("Sectors") or []
    hits = []
    for s in walk(sectors):
        n = name_of(s)
        if n and config.FLOOR_RE.search(n) and looks_available(s) is not False:
            hits.append(n)
    res.hits = sorted(set(hits))
    res.floor = bool(hits)
    res.details = "секторов в продаже: %d (%s)" % (len(sectors), ", ".join(sorted({name_of(s) for s in sectors if name_of(s)}))[:300])
    (config.DEBUG_DIR / "fanaticka_last.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return res


async def check_friday(get_browser) -> Result:
    c = config.FRIDAY
    res = Result("fridayticket", c["url"])
    browser = await get_browser()
    page = await browser.new_page()
    api = f"/api/wg/{c['widget']}/events/{c['event']}"
    captured = {}

    async def on_resp(r):
        path = r.url.split("fridayticket.com", 1)[-1].split("?", 1)[0]
        path = path.replace("/__edge", "", 1)
        if not path.startswith(api):
            return
        try:
            text = await r.text()
        except Exception:
            text = ""
        prev = captured.get(path)
        if prev and prev[0] == 200 and r.status != 200:
            return
        captured[path] = (r.status, text)

    page.on("response", lambda r: asyncio.ensure_future(on_resp(r)))
    try:
        await page.goto(c["url"], wait_until="domcontentloaded", timeout=90000)
        await asyncio.sleep(random.uniform(3, 5))
        if await is_challenge(page) and not await solve_turnstile(page):
            res.ok = False
            res.error = "не прошёл проверку Cloudflare Turnstile"
            await page.screenshot(path=str(config.DEBUG_DIR / "friday_challenge.png"))
            return res
        try:
            await page.wait_for_load_state("networkidle", timeout=30000)
        except Exception:
            pass
        for _ in range(10):
            if api + "/map" in captured and captured[api + "/map"][0] != 502:
                break
            await asyncio.sleep(2)
        await asyncio.sleep(random.uniform(2, 4))

        def js(path):
            st, t = captured.get(path, (0, ""))
            try:
                return st, json.loads(t)
            except Exception:
                return st, None

        _, ev = js(api)
        sale_status = ((ev or {}).get("data") or {}).get("saleStatus", "")
        floor_ids = set(c["floor_ids"])
        names = {}
        _, sc = js(api + "/schema")
        try:
            for sid, sct in sc["data"]["map"]["sectors"].items():
                names[int(sid)] = sct.get("name", "")
                if config.FLOOR_RE.search(sct.get("name", "")):
                    floor_ids.add(int(sid))
        except Exception:
            pass

        map_status, data = js(api + "/map")
        legend = " ".join((await page.inner_text("body")).split())[:300]
        if map_status == 0:
            res.ok = False
            res.error = "виджет не запросил карту продаж"
            await page.screenshot(path=str(config.DEBUG_DIR / "friday_nomap.png"))
            return res
        if map_status != 200:
            res.details = f"saleStatus={sale_status}, карта продаж пуста (map {map_status})"
            return res

        res.sale_open = True
        (config.DEBUG_DIR / "friday_map.json").write_text(captured[api + "/map"][1])
        hits = set()
        for path, (st, t) in captured.items():
            if st != 200 or "/map" not in path:
                continue
            try:
                d0 = json.loads(t)
            except Exception:
                continue
            sector_from_path = None
            if "/map/sectors/" in path:
                sector_from_path = int(path.rsplit("/", 1)[-1])
            for d in walk(d0):
                sid = d.get("sectorId", d.get("sector_id", d.get("sector", sector_from_path)))
                if isinstance(sid, (int, str)) and str(sid).isdigit() and int(sid) in floor_ids and looks_available(d):
                    hits.add(names.get(int(sid)) or f"sector {sid}")
            if isinstance(d0, dict):
                for key in ("data", "sectors"):
                    block = d0.get(key)
                    if isinstance(block, dict):
                        for k, v in block.items():
                            if str(k).isdigit() and int(k) in floor_ids and isinstance(v, (dict, list)):
                                if any(looks_available(x) for x in walk(v)):
                                    hits.add(names.get(int(k)) or f"sector {k}")
        res.hits = sorted(hits)
        res.floor = bool(hits)
        res.details = f"saleStatus={sale_status}, карта продаж открыта; {legend[:200]}"
        if not res.floor:
            res.details += " — танцпол в ответе не найден, проверь вручную"
        return res
    except Exception as e:
        res.ok = False
        res.error = f"{type(e).__name__}: {e}"
        return res
    finally:
        await page.close()


class PassoWatcher:
    def __init__(self):
        self.page = None
        self.browser = None
        self.api_url = None
        self.loaded_at = 0.0

    async def _load(self, browser):
        c = config.PASSO
        if self.page is not None:
            try:
                await self.page.close()
            except Exception:
                pass
        self.browser = browser
        self.page = await browser.new_page()
        captured = []

        async def on_resp(r):
            if "geteventdetails" in r.url.lower():
                try:
                    captured.append((r.url, await r.json()))
                except Exception:
                    pass

        self.page.on("response", lambda r: asyncio.ensure_future(on_resp(r)))
        await self.page.goto(c["url"], wait_until="domcontentloaded", timeout=90000)
        await asyncio.sleep(random.uniform(3, 5))
        if await is_challenge(self.page):
            await solve_turnstile(self.page)
        for _ in range(20):
            if captured:
                break
            await asyncio.sleep(1.5)
        text = (await self.page.inner_text("body")).lower()
        if "you have been blocked" in text or "you are unable to access" in text:
            raise RuntimeError("Cloudflare заблокировал IP сервера")
        if not captured:
            raise RuntimeError("не пришёл ответ geteventdetails")
        self.api_url = captured[-1][0]
        self.loaded_at = time.time()
        return captured[-1][1]

    async def _fetch(self):
        r = await self.page.evaluate(
            "async (u) => { const r = await fetch(u, {headers: {'Accept': 'application/json, text/plain, */*', 'Content-Type': 'text/plain', 'currentculture': 'tr-TR'}}); return {s: r.status, t: await r.text()}; }",
            self.api_url,
        )
        if r["s"] != 200:
            raise RuntimeError(f"api http {r['s']}")
        return json.loads(r["t"])

    async def get(self, browser):
        stale = time.time() - self.loaded_at > random.uniform(1500, 2100)
        if self.page is None or self.page.is_closed() or self.browser is not browser or stale or not self.api_url:
            return await self._load(browser)
        try:
            return await self._fetch()
        except Exception as e:
            log.info("passo fetch failed (%s), reloading page", e)
            return await self._load(browser)


passo_watcher = PassoWatcher()


async def check_passo(get_browser) -> Result:
    c = config.PASSO
    res = Result("passo", c["url"])
    try:
        data = await passo_watcher.get(await get_browser())
    except Exception as e:
        res.ok = False
        res.error = f"{type(e).__name__}: {e}"
        return res
    details = data.get("value") if isinstance(data, dict) else None
    if not isinstance(details, dict):
        res.ok = False
        res.error = "пустой ответ geteventdetails"
        return res
    cats = details.get("categories") or []
    res.hits = sorted({x.get("name", "") for x in cats if config.FLOOR_RE.search(x.get("name", ""))})
    res.floor = bool(res.hits)
    res.sale_open = bool(cats) and bool(details.get("isAvailable"))
    res.details = "категории в продаже: " + ", ".join(x.get("name", "") for x in cats)
    return res


async def check_official(get_browser) -> Result:
    c = config.OFFICIAL
    res = Result("maxkorzh.asia", c["url"])
    try:
        async with http_client(headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}) as cl:
            r = await cl.get(c["url"])
    except Exception as e:
        res.ok = False
        res.error = f"{type(e).__name__}: {e}"
        return res
    if r.status_code in (403, 429):
        res.ok = False
        res.blocked = True
        res.error = f"http {r.status_code}"
        return res
    body = r.text
    if r.status_code != 200 or len(body) < 50000 or not re.search(r"корж|korzh", body[:5000], re.I):
        res.ok = False
        res.error = f"странный ответ: http {r.status_code}, {len(body)} байт"
        return res
    soldout = c["soldout_re"].findall(body)
    links = sorted({u.split("?", 1)[0] for u in c["seller_re"].findall(body)})
    reasons = []
    if not soldout:
        reasons.append("пропала надпись SOLD OUT / «билеты распроданы»")
    if links:
        reasons.append("на сайте появились ссылки на билеты: " + ", ".join(links))
    res.hits = reasons
    res.floor = bool(reasons)
    res.sale_open = res.floor
    res.headline = "🚨 maxkorzh.asia: похоже, билеты снова в продаже!"
    res.details = f"sold out: {len(soldout)} упоминаний, ссылок на продавцов: {len(links)}"
    return res


CHECKERS = {
    "official": check_official,
    "iticket": check_iticket,
    "fanaticka": check_fanaticka,
    "friday": check_friday,
    "passo": check_passo,
}
