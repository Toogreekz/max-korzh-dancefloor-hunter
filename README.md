# Монитор билетов Max Korzh — Стамбул, 3 июля 2027

Примерно раз в минуту (60 с ± 5–10 с, иногда раунд или отдельный сайт пропускается, после 403/429 сайт уходит в нарастающую паузу) проверяет продавцов с maxkorzh.asia и пишет в Telegram (и/или на почту), когда появляются билеты на танцпол: **General Admission** или **Golden Circle**.

| Сайт | Как проверяется | Танцпол |
|---|---|---|
| maxkorzh.asia (официальный) | HTTP, ищет «SOLD OUT» / «распроданы» и ссылки на продавцов | тревога, если SOLD OUT пропал или вернулись ссылки на билеты |
| iticket.com.tr | HTTP к `manifest.iticket.com.tr`; при очереди — через браузер | сектора 15630 (GA), 15629 (Golden Circle) + поиск по названию |
| fanaticka.tr | HTTP к `api.fanaticka.eu` | при открытии продаж — поиск секторов по названию |
| maxkorzh.fridayticket.com | браузер (patchright + Chrome под Xvfb), клик по Cloudflare Turnstile, перехват ответов виджета | сектора 201 (GA), 210 (Golden Circle). ⚠️ С IP дата-центра Turnstile не проходит, по умолчанию выключен |
| passo.com.tr | браузер держит открытую страницу и раз в минуту запрашивает `geteventdetails` | категории с GA / Golden Circle / Saha в названии; Cloudflare может блокировать IP |

## Уведомления
По умолчанию `ONLY_FLOOR=1`: приходят только сообщения о танцполе. Вместе с первым сообщением (и с каждым напоминанием) сохраняется снимок страницы в `data/snapshots/` (HTML + PNG + PDF), PDF отправляется в Telegram. Хранятся последние `SNAPSHOT_KEEP` файлов.

- 🔥 танцпол появился; пока он в продаже, напоминание раз в `REMIND_EVERY_SEC` (по умолчанию 1 час);
- ❌ танцпол снова пропал;
- ℹ️ продажи на сайте открылись, но танцпола нет;
- ⚠️ сайт не проверяется `FAILS_BEFORE_ALERT` раз подряд, ✅ проверка снова работает;
- сообщение при запуске и раз в сутки «я жив» с текущей сводкой.

## Настройка Telegram
1. В @BotFather: `/newbot` → получите токен.
2. Напишите своему боту любое сообщение, затем откройте `https://api.telegram.org/bot<TOKEN>/getUpdates` и возьмите `chat.id`.
3. Пропишите `TG_TOKEN` и `TG_CHAT_ID` в `.env`.

## Запуск на сервере (Docker, x86_64)
```bash
cp .env.example .env
docker compose up -d --build
docker compose run --rm monitor --test-notify
docker compose run --rm monitor --once
docker compose logs -f
```
Данные (состояние, профиль Chrome, снимки страниц, отладочные дампы) лежат в `./data`.

Код смонтирован в контейнер томом (`./app:/app/app:ro`), поэтому для обновления пересобирать образ не нужно:
```bash
git pull
docker compose restart
```
Образ весит около 2 ГБ. Перед `docker compose build` на маленьком сервере освободите место (`docker builder prune -af`) и следите за `df -h`.

Основные переменные `.env`: `SITES` (список проверок: `official,iticket,fanaticka,passo,friday`), `INTERVAL_SEC`, `JITTER_MIN_SEC`/`JITTER_MAX_SEC`, `ROUND_SKIP_PROB`, `SITE_SKIP_PROB`, `ONLY_FLOOR`, `REMIND_EVERY_SEC`.

## Локально (macOS)
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.main --once
```

## Структура
- `app/config.py` — URL, ID событий и секторов, настройки из env
- `app/sites.py` — проверки по сайтам
- `app/browser.py` — браузер и прохождение Turnstile
- `app/snapshot.py` — снимок страницы (HTML, PNG, PDF)
- `app/notify.py` — Telegram и SMTP
- `app/main.py` — цикл, состояние, логика уведомлений
