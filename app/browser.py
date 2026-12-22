import asyncio
import logging
import random

from patchright.async_api import async_playwright

from . import config

log = logging.getLogger("browser")

CHALLENGE_MARKERS = ("не робот", "verify you are human", "just a moment", "подтвердите, что вы человек", "checking your browser")


class Browser:
    def __init__(self):
        self._pw = None
        self.ctx = None

    async def __aenter__(self):
        self._pw = await async_playwright().start()
        self.ctx = await self._pw.chromium.launch_persistent_context(
            str(config.PROFILE_DIR),
            channel="chrome",
            headless=config.HEADLESS,
            no_viewport=True,
            args=config.CHROME_ARGS or None,
        )
        return self

    async def __aexit__(self, *exc):
        try:
            await self.ctx.close()
        finally:
            await self._pw.stop()

    async def new_page(self):
        return await self.ctx.new_page()


async def human_pause(a=0.6, b=1.8):
    await asyncio.sleep(random.uniform(a, b))


async def is_challenge(page) -> bool:
    try:
        text = (await page.inner_text("body", timeout=5000)).lower()
    except Exception:
        return False
    return any(m in text for m in CHALLENGE_MARKERS) and len(text) < 2000


async def solve_turnstile(page, timeout=100) -> bool:
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout
    clicks = 0
    await asyncio.sleep(random.uniform(4, 6))
    while loop.time() < deadline:
        if not await is_challenge(page):
            return True
        frames = [f for f in page.frames if "challenges.cloudflare.com" in f.url]
        if frames and clicks < 3:
            try:
                el = await frames[0].frame_element()
                bb = await el.bounding_box()
                if bb and bb["width"] > 50:
                    x = bb["x"] + 28 + random.uniform(-4, 4)
                    y = bb["y"] + bb["height"] / 2 + random.uniform(-4, 4)
                    await page.mouse.move(x - random.uniform(60, 160), y - random.uniform(20, 80))
                    await page.mouse.move(x, y, steps=random.randint(10, 25))
                    await human_pause(0.1, 0.4)
                    await page.mouse.click(x, y)
                    clicks += 1
                    log.info("turnstile click #%d", clicks)
                    for _ in range(8):
                        await asyncio.sleep(2)
                        if not await is_challenge(page):
                            return True
                    continue
            except Exception as e:
                log.debug("turnstile click failed: %s", e)
        await asyncio.sleep(random.uniform(2.5, 4))
    return not await is_challenge(page)
