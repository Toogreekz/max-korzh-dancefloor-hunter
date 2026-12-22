import os
import re
from pathlib import Path

FLOOR_RE = re.compile(
    r"general\s*admission|golden\s*circle|\bGA\b|dance\s*floor|fan\s*zone|танцпол|фан[\s-]*зон|pitch|saha|ayakta|standing",
    re.I,
)

TG_TOKEN = os.getenv("TG_TOKEN", "")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
MAIL_TO = os.getenv("MAIL_TO", "")

INTERVAL = float(os.getenv("INTERVAL_SEC", "60"))
JITTER_MIN = float(os.getenv("JITTER_MIN_SEC", "5"))
JITTER_MAX = float(os.getenv("JITTER_MAX_SEC", "10"))
ROUND_SKIP_PROB = float(os.getenv("ROUND_SKIP_PROB", "0.08"))
SITE_SKIP_PROB = float(os.getenv("SITE_SKIP_PROB", "0.1"))
BROWSER_RECYCLE_SEC = int(os.getenv("BROWSER_RECYCLE_SEC", "3600"))
SNAPSHOT_KEEP = int(os.getenv("SNAPSHOT_KEEP", "60"))
REMIND_EVERY = int(os.getenv("REMIND_EVERY_SEC", "3600"))
FAILS_BEFORE_ALERT = int(os.getenv("FAILS_BEFORE_ALERT", "3"))
HEADLESS = os.getenv("HEADLESS", "0") == "1"
ONLY_FLOOR = os.getenv("ONLY_FLOOR", "1") == "1"
CHROME_ARGS = [a for a in os.getenv("CHROME_ARGS", "").split() if a]
ENABLED_SITES = [s.strip() for s in os.getenv("SITES", "official,iticket,fanaticka,passo").split(",") if s.strip()]

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "state.json"
PROFILE_DIR = DATA_DIR / "chrome-profile"
DEBUG_DIR = DATA_DIR / "debug"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)
SNAPSHOT_DIR = DATA_DIR / "snapshots"
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

OFFICIAL = {
    "url": "https://maxkorzh.asia/",
    "soldout_re": re.compile(r"sold\s*-?\s*out|распродан|билеты закончились|tükendi", re.I),
    "seller_re": re.compile(r"https?://[^\"'\s<>]*(?:iticket\.com\.tr|fanaticka\.tr|fridayticket\.com|passo\.com\.tr|biletix|bubilet|ticketmaster|kassir|ticketon)[^\"'\s<>]*", re.I),
}
ITICKET = {
    "url": "https://iticket.com.tr/en/events/concerts/istanbul/max-korzh-bileti/55174",
    "event_id": 11807,
    "session_id": 55174,
    "floor_ids": {15629, 15630},
}
FANATICKA = {
    "url": "https://fanaticka.tr/event/maxkorzh_istanbul27",
    "api": "https://api.fanaticka.eu/api/v1/events/book/details/maxkorzh_istanbul27?dtype=1024",
}
FRIDAY = {
    "url": "https://maxkorzh.fridayticket.com/widget/160/543",
    "widget": 160,
    "event": 543,
    "floor_ids": {201, 210},
}
PASSO = {
    "url": "https://www.passo.com.tr/en/event/max-korzh-besiktas-tupras-stadyumu-konser-biletleri/14685319",
}
