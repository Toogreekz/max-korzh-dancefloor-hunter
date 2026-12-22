import asyncio
import logging
import random
from datetime import datetime
from pathlib import Path

from . import config
from .browser import is_challenge, solve_turnstile

log = logging.getLogger("snapshot")


def _cleanup() -> None:
    files = sorted(config.SNAPSHOT_DIR.glob("*"), key=lambda p: p.stat().st_mtime)
    for p in files[:-config.SNAPSHOT_KEEP]:
        try:
            p.unlink()
        except Exception:
            pass


async def take(browser, site: str, url: str) -> dict:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = config.SNAPSHOT_DIR / f"{stamp}_{site}"
    out = {}
    page = await browser.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=90000)
        await asyncio.sleep(random.uniform(4, 6))
        if await is_challenge(page):
            await solve_turnstile(page)
        try:
            await page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        await asyncio.sleep(random.uniform(3, 5))
        html_path = Path(f"{base}.html")
        html_path.write_text(await page.content(), encoding="utf-8")
        out["html"] = html_path
        try:
            png = Path(f"{base}.png")
            await page.screenshot(path=str(png), full_page=True)
            out["png"] = png
        except Exception as e:
            log.warning("screenshot failed: %s", e)
        try:
            pdf = Path(f"{base}.pdf")
            await page.emulate_media(media="screen")
            await page.pdf(path=str(pdf), format="A4", print_background=True)
            out["pdf"] = pdf
        except Exception as e:
            log.warning("pdf failed: %s", e)
    except Exception as e:
        log.warning("snapshot %s failed: %s", site, e)
    finally:
        try:
            await page.close()
        except Exception:
            pass
        _cleanup()
    log.info("snapshot %s: %s", site, {k: str(v) for k, v in out.items()})
    return out
