# AutoCY

Personal PWA that collects cars for sale in Cyprus from Bazaraki, Facebook Marketplace, Facebook groups,
Telegram channels/groups and Instagram, and lets you filter them, save them and track price changes.

## How it works

```
 phone (PWA) ──HTTPS──> Caddy ──> FastAPI (backend/autocy/api.py) ──> SQLite
                                    │ scheduler: up to 5 searches a day + "Search now"
                                    └─ scrape.run()
                                         ├─ bazaraki        free stealth browser, Monid fallback ($0.0025/page)
                                         ├─ fb_marketplace  the logged-in spare Facebook account (free), else the anonymous
                                         │                  browser (Facebook sends data-centre IPs to its login page),
                                         │                  else Monid's page fetcher
                                         ├─ telegram        free: t.me/s previews, or the account (groups + search)
                                         ├─ fb_groups       logged-in spare account in the server browser (free);
                                         │                  without it Monid/Apify per post (~$0.0026), off by default
                                         ├─ instagram       Monid/Apify, per post (~$0.0014), off by default
                                         └─ websites        any car site / dealer stock page, fetched directly (free)
```

- **Live search** (`live.py`): when you search, the server asks Bazaraki (filtered URL, newest 2 pages), Marketplace
  (`query=` + price range) and the 25 busiest Telegram channels/groups (the account's own search; the free web
  preview search misses a lot) for those filters right then. A Telegram FloodWait pauses live Telegram search until
  it passes. Stored results show at once, live ones as each platform answers.
  The same filters within 10 minutes reuse the last answer. Telegram posts edited to say SOLD/продано/πουλήθηκε
  get a sold tag; Marketplace reports sold itself; sold Bazaraki ads are found by the weekly sweep. Recently sold cars stay in results for two weeks with the tag.
- Each scheduled run only fetches what is new since the last run (newest first, stop at known listings).
- Once a week (`AUTOCY_SWEEP_DAYS`) a run does a **full sweep**: every Bazaraki page (~205) and every Marketplace
  price slice (split until each fits on one page, up to `AUTOCY_FB_SWEEP_PAGES`). After a complete sweep, listings
  that were not seen are marked removed (sold). `autocy backfill` runs both sweeps immediately.
- Every Facebook group, Instagram account and Telegram channel is read on every run; a newly found one is read
  back `AUTOCY_BACKFILL_DAYS` (30). Social posts older than `AUTOCY_SOCIAL_MAX_AGE_DAYS` (45) are hidden as stale.
- `discovery.py` finds new Telegram channels, Facebook groups and Instagram dealers weekly (web search via
  Monid, plus Telegram's own search when the account is connected). Sources with no car ads after 3 checks are
  switched off automatically.
- `sources/websites.py` reads any car website generically: schema.org JSON-LD when present, otherwise "cards"
  (a link to a detail page plus the text around it) parsed like a social post; it follows pagination and marks
  cars that left a dealer's stock as removed. Sites are seeded (Motoraki, Cyprus Car Deals, CarMarket, car.cy,
  offer.com.cy, dealers) and more are found by discovery; any site can be added on the Sources page.
- `parse.py` turns free-text posts (English, Greek, Russian, Greeklish) into make/model/year/price/mileage/etc.
- Saved listings are re-checked on every run for price changes and sold/removed status (Bazaraki, Marketplace).
- Northern Cyprus listings are filtered out.
- Marketplace uses one island-wide feed (`AUTOCY_FB_CENTER`=limassol, `AUTOCY_FB_RADIUS`=200 km). When a page is
  entirely newer than the last visit, it is split into price bands (and bands into halves) so nothing is missed.
- Monid spend is tracked per run and per month. The Sources page has a **monthly limit** (default $5,
  `AUTOCY_MONTHLY_BUDGET`) and an on/off switch per source; once the limit is reached, runs carry on with free
  fetching only. Facebook groups and Instagram (paid per post) start switched off.
- If Marketplace pages have to be bought from Monid because the free browser is blocked, the full Marketplace
  sweep runs monthly (`AUTOCY_PAID_SWEEP_DAYS`) instead of weekly.

| Source | Normal search | Full sweep | Month (3 searches/day) |
|---|---|---|---|
| Bazaraki | $0 (browser) / ~$0.003 | $0 / ~$0.52 (~207 pages) | $0 / ~$2.50 |
| Marketplace | $0 (browser) / $0.003–0.02 | $0 / ~$1–3 (up to $3.75) | $0 / ~$3–6 |
| Telegram, websites | $0 | — | $0 |
| Facebook groups | ~$0.03 + $0.0026 per new post | first read ~$0.39 per group | ~$10–25 |
| Instagram | ~$0.02–0.15 | first read ~$0.06 per account | ~$2–5 |
| Discovery (web search) | ~$0.04 every 3 days | — | ~$0.40 |

## Server setup

On a fresh Ubuntu 22.04/24.04 server, as root, with the repo public while it downloads (it holds no keys):

```sh
BRANCH=claude/cyprus-car-listings-pwa-td60me bash <(curl -fsSL "https://raw.githubusercontent.com/YeaterMax/AutoCY/claude/cyprus-car-listings-pwa-td60me/deploy/install.sh?nocache=$(date +%s)")
```

It asks for an app password and a Monid key (Bazaraki blocks data-centre browsers, so Bazaraki is read through
Monid, ~$0.10/day), then prints the app's URL. Then, in the app,
Sources → Accounts:

- **Telegram**: phone number of a spare account, the code Telegram sends, and (once) the api_id/api_hash from
  my.telegram.org. Searches every channel and group.
- **Facebook**: email + password of a spare account; the server's browser logs in, asks the app for a code if
  Facebook wants one, and keeps only the session (data/facebook.json), not the password. Facebook groups are then
  read for free and found with Facebook's own group search.

Run searches from the app (Sources → Search all sources now). `journalctl -u autocy -f` shows the logs. Running
`autocy scrape`/`autocy backfill` while the service is up competes with it for the Telegram session; stop the service
first (`systemctl stop autocy`).

Re-run the install command to update.

## Development

```sh
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python -m pytest -q
AUTOCY_DATA=./data ../.venv/bin/python -m autocy serve     # API on :8000
cd frontend && npm install && npm run dev                  # UI on :5173, proxies /api
```
