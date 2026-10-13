# AutoCY

Personal PWA that collects cars for sale in Cyprus from Bazaraki, Facebook Marketplace, Facebook groups,
Telegram channels/groups and Instagram, and lets you filter them, save them and track price changes.

## How it works

```
 phone (PWA) ──HTTPS──> Caddy ──> FastAPI (backend/autocy/api.py) ──> SQLite
                                    │ scheduler: up to 5 searches a day + "Search now"
                                    └─ scrape.run()
                                         ├─ bazaraki        free stealth browser, Monid fallback ($0.0025/page)
                                         ├─ fb_marketplace  Monid page fetch, logged out ($0.0025/city)
                                         ├─ telegram        free: t.me/s previews, or the account (groups + search)
                                         ├─ fb_groups       Monid/Apify, per post (~$0.0026)
                                         └─ instagram       Monid/Apify, per post (~$0.0014)
```

- Each run only fetches what is new since the last run (newest first, stop at known listings).
- `discovery.py` finds new Telegram channels, Facebook groups and Instagram dealers weekly (web search via
  Monid, plus Telegram's own search when the account is connected). Sources with no car ads after 3 checks are
  switched off automatically.
- `parse.py` turns free-text posts (English, Greek, Russian, Greeklish) into make/model/year/price/mileage/etc.
- Saved listings are re-checked on every run for price changes and sold/removed status (Bazaraki, Marketplace).
- Northern Cyprus listings are filtered out.
- Monid spend per run is capped (`AUTOCY_MONID_BUDGET`, default $0.30).

## Server setup

On a fresh Ubuntu 24.04 server, as root:

```sh
read -rs -p "GitHub token: " GH_TOKEN; echo; export GH_TOKEN BRANCH=main
bash <(curl -fsSL -H "Authorization: Bearer $GH_TOKEN" \
  https://raw.githubusercontent.com/YeaterMax/AutoCY/$BRANCH/deploy/install.sh)
```

The token is a GitHub fine-grained token with read-only "Contents" access to this repo. The script asks for an
app password, the Monid API key and (optionally) Telegram API credentials, then prints the app's URL.

Afterwards:

```sh
autocy telegram-login   # connect the Telegram account (phone number + login code)
autocy backfill         # one-time load of all current Bazaraki ads
autocy scrape           # run a search now
journalctl -u autocy -f # logs
```

Re-run the install command to update.

## Development

```sh
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python -m pytest -q
AUTOCY_DATA=./data ../.venv/bin/python -m autocy serve     # API on :8000
cd frontend && npm install && npm run dev                  # UI on :5173, proxies /api
```
