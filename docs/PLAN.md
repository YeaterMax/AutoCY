# AutoCY — implementation plan (handoff)

This document is for the agent taking over AutoCY. It describes what the owner wants, what is already built
and verified, and the remaining work in order, with acceptance criteria for each task. Read it fully, then
`README.md`, then the code under `backend/autocy/` and `frontend/src/`.

---

## 1. Product brief

A **personal** (single user, not public) PWA that finds **cars for sale in Cyprus** across every place they are
listed, with a clean, simple UI in aesthetic dark tones (light/dark follows the device setting).

Must have:

- **Sources:** Bazaraki, other classifieds and dealer websites, Facebook Marketplace (**non-negotiable**),
  Facebook groups, Telegram channels and groups, Instagram dealer pages, and any other channel where Cyprus
  car listings appear.
- **Find sources automatically.** The owner should not have to supply links; links they add manually are a bonus.
- **Filters:** brand, model, year, price, engine, body type, fuel, gearbox, mileage, location, colour,
  drivetrain, source, free-text search.
- **Saved listings** with all their information, updated on every scrape (price changes, sold/removed).
- Listings refresh with every scrape. No notifications yet (planned later).

Decisions already made with the owner (do not re-open):

| Topic | Decision |
|---|---|
| Use | Personal only. Store what the app needs; link back to originals. |
| Region | **Exclude Northern Cyprus.** |
| TikTok | Skip. |
| Viber | Interesting, but **after** the beta works, as an experiment. |
| Scrape frequency | **At most 5 runs a day**, not necessarily every day. Plus a manual "Search now". |
| Hosting | Spaceship VPS "Standard 1" (1 vCPU, 2 GB RAM, €4.38/mo), Ubuntu 24.04, Europe. |
| Paid scraping | [Monid](https://monid.ai) (one API key, many providers). Keep spend low, but **no hard cap**: up to ~$0.10 per search is fine. |
| Coverage | **The whole (Greek-Cypriot) island**, not a handful of cities. |
| Telegram | Owner's **secondary** Telegram account, logged in on the server. |
| Notifications | Later (web push), not in the beta. |
| Native app | Later (wrap the PWA, e.g. Capacitor). |

---

## 2. Ground rules for the implementing agent

1. **Secrets never go in chat, in the repo, or in logs.** They live only in `/etc/autocy.env` on the server
   (written by `deploy/install.sh`). That covers the Monid key, the app password, Telegram api_id/api_hash,
   the Telegram session file, and GitHub tokens. The owner's first Monid key was pasted in a chat and must be
   considered compromised. Make sure it has been rotated.
2. **Money:** every Monid call goes through `autocy.monid.Monid`, which tracks cost per run. The owner does
   **not** want a hard cap (`AUTOCY_MONID_BUDGET` exists but is unset); the target is ≤ ~$0.10 per search, so
   design for that and make spend visible instead. Before adding a paid call, check its price with
   `monid inspect -p <provider> -e <endpoint>` and start with tiny limits (3–10 results). Report spend to the
   owner when you test.
3. **Incremental by default:** every source fetches newest first and stops when it reaches known items
   (`ctx.known(...)`, channel `cursor`). Never re-scrape everything on a schedule.
4. **Tests:** parsers are tested against **real saved pages** in `backend/tests/fixtures/` (gzipped). When you
   add or fix a parser, save a real sample there first and write the test against it. Run
   `cd backend && ../.venv/bin/python -m pytest -q`. Keep it green.
5. **Frontend:** `cd frontend && npm run build` must pass (it type-checks first). Check UI changes at phone
   width (390×844) in **both** colour schemes.
6. **Git:** work on a branch, small commits with clear messages, push. Don't push to `main` without the owner's OK.
7. **North Cyprus filter, non-car filter and price sanity** live in `parse.py`/`vocab.py`. Reuse them in every
   new source.

---

## 3. Architecture (as built)

```
phone (PWA) ─HTTPS─> Caddy (sslip.io cert) ─> uvicorn/FastAPI  backend/autocy/api.py
                                               ├─ SQLite  /var/lib/autocy/autocy.db   (db.py)
                                               ├─ in-process scheduler (api.py::_scheduler, Cyprus time)
                                               └─ scrape.run()  (scrape.py)
                                                    ├─ discovery.discover()   weekly: new channels/groups/accounts
                                                    ├─ sources/bazaraki.py      stealth browser → Monid fallback
                                                    ├─ sources/fb_marketplace.py  Monid page fetch (logged out)
                                                    ├─ sources/telegram.py     t.me/s preview (free) or Telethon account
                                                    ├─ sources/social.py       FB groups + Instagram via Monid/Apify
                                                    ├─ refresh_saved()          re-check saved listings
                                                    └─ purge (45 days unseen, unless saved) + prune dead channels
```

Key files:

| File | What it does |
|---|---|
| `backend/autocy/models.py` | `Listing` dataclass, the one normalised shape every source produces. |
| `backend/autocy/parse.py` + `vocab.py` | Free text → make/model/year/price/km/engine/fuel/gearbox/body/colour/drivetrain/district. EN/GR/RU/Greeklish. North filter, non-car filter, `plausible_price`. |
| `backend/autocy/db.py` | Schema, `upsert` (keeps known fields, records price history), `search` (all filters, `include_unknown`), facets, saved, channels, runs, kv. |
| `backend/autocy/monid.py` | Async Monid client: `run()` (start, poll, download output, track cost, optional budget), `fetch_html()` (context.dev → mrscraper fallback). |
| `backend/autocy/sources/base.py` | `Context` (db, monid, notes), `iter_json_objects` (pull embedded JSON out of HTML), `relative_time`. |
| `backend/autocy/discovery.py` | Seeds + weekly web search (Monid `search1api`) + Telegram search → `channels` table. |
| `backend/autocy/scrape.py` | One run: discovery → each source → upsert → refresh saved → purge/prune. Single run at a time (lock). |
| `backend/autocy/api.py` | REST API, password cookie auth, scheduler, serves `frontend/dist`. |
| `backend/autocy/__main__.py` | CLI: `serve`, `scrape`, `backfill`, `discover`, `telegram-login`. |
| `frontend/src/` | React + Vite PWA: `App.tsx` (search/saved/tabs), `components/FilterSheet`, `DetailSheet`, `ListingCard`, `StatusPage`; theme in `styles.css` (CSS variables, `prefers-color-scheme`). |
| `deploy/install.sh` | Idempotent Ubuntu setup: packages, Node 20, swap, user, clone, venv, patchright Chromium, build, systemd, Caddy, ufw, `/usr/local/bin/autocy` wrapper. |

### API

| Method | Path | Notes |
|---|---|---|
| POST | `/api/login` | `{password}` → httpOnly cookie |
| GET | `/api/listings` | Query: `q, make, model, fuel, gearbox, body, color, drivetrain, district, source` (comma lists), `year_min/max, price_min/max, km_min/max, engine_min/max, include_unknown=1/0, sort=newest/price_asc/price_desc/km_asc/year_desc, limit, offset` |
| GET | `/api/listings/{id}` | Includes `price_history`, `also_on` (same car on other sources) |
| POST | `/api/listings/{id}/save` | `{saved: bool}` |
| GET | `/api/saved` | Saved listings with price history |
| GET | `/api/facets` | Makes/models with counts, distinct values per field |
| GET | `/api/status` | Runs, Monid balance, month cost, schedule, channels |
| POST | `/api/refresh` | Start a run now |
| PUT | `/api/schedule` | `{times: ["HH:MM"…≤5], days: [0-6], enabled}` |
| POST/PATCH | `/api/channels` | Add a channel / enable-disable |

### Measured facts (Oct 2026)

- **Bazaraki:** Cloudflare challenges datacenter IPs (plain requests and plain headless Chrome both blocked).
  List pages embed adverts as JSON in Next.js flight data (`self.__next_f.push`), 60 per page, newest first,
  ~12,300 cars in total. VIP ads repeat on every page. `?page=2` works.
  Monid `context.dev /web/scrape/html` gets through for **$0.0025/page**; `mrscraper` for ~$0.009.
- **Facebook Marketplace, logged out**, via Monid context.dev ($0.0025/page):
  `https://www.facebook.com/marketplace/{city}/vehicles?sortBy=creation_time_descend&exact=false` returns
  **24 listings** with id, title, price, city, photo, `creation_time`, `is_sold`/`is_pending`. Sometimes a bare
  login wall comes back (retry once). The Nicosia page includes many northern listings (filtered out).
  No mileage in the logged-out feed.
- **Telegram:** public channels have a free web preview at `t.me/s/<name>` (≈7–20 posts per page,
  `?before=<id>` to page back). Some channels post text and photos as two messages linked by `#id<hash>`; this
  is handled. Groups have no preview and need the account.
- **Facebook groups** (Monid `apify /apify/facebook-groups-scraper`): ~$0.0026/post + $0.001/call; sale posts
  have `title`, `price`, `location`, `attachments`.
- **Instagram** (Monid `apify /apify/instagram-api-scraper`): ~$0.0014/post; dealer accounts post a lot of
  promos, which the parser rejects.
- **Discovery** (Monid `search1api /search`, $0.001/query) found 26 FB car groups, 8 IG dealers and several
  Telegram channels on its first run.
- **car.cy and carmarket.cy:** could not be fetched from the dev sandbox, even via Monid (HTTP 400). Unknown
  whether the sites are up.

---

## 4. Status: verified vs not verified

Verified (unit tests on real pages, plus one real end-to-end run in a sandbox):

- Parsers: Bazaraki list page, Marketplace city page, Telegram preview page, FB group posts, Instagram posts,
  free-text parser (26 tests).
- End-to-end run: discovery → Bazaraki (via Monid fallback) → Marketplace → DB → API → PWA screens.

**Not verified yet** (expect fixes here):

1. `deploy/install.sh` has never run on a real server.
2. Stealth browser (patchright) against Bazaraki's Cloudflare from the Spaceship IP.
3. Telegram over the network (the sandbox couldn't reach t.me), and the whole Telethon account path:
   login, `iter_messages` on public groups the account hasn't joined, `download_media(thumb=-1)`, Telegram
   search discovery, FloodWait handling.
4. `bazaraki.parse_detail` on a **real advert page** (only tested against a list page).
5. `fb_marketplace.parse_item` on a **real item page**.
6. Instagram **hashtag** URLs (`/explore/tags/<tag>/`) through the Apify actor (only profiles were tested).
7. `Monid.run` downloading outputs that come back as a `download_link` (the Python path; the CLI path worked).
8. Scheduler firing at the configured times on the server.

---

## 5. Work plan

Each task has steps and **acceptance criteria (AC)**. Do the phases in order. Within a phase, the order is a
suggestion.

### Phase 0 — Deploy and verify the beta (highest priority)

**0.1 Server install**
- Owner provides the server (Ubuntu 24.04) and runs the command in `README.md` with
  `BRANCH=claude/cyprus-car-listings-pwa-td60me` (or `main` once merged). Prerequisites: a fine-grained GitHub
  token with read-only Contents on the repo, a **new** Monid key, and optionally Telegram api_id/api_hash
  from my.telegram.org. All typed on the server only.
- Fix whatever breaks in `install.sh`. Likely spots: patchright `install-deps`/`install` with
  `PLAYWRIGHT_BROWSERS_PATH`; `sudo -u autocy` permissions on `/var/lib/autocy`; npm build on 2 GB RAM (swap is
  added first); Caddy issuing a cert for `<ip-dashed>.sslip.io` (ports 80/443 open in the Spaceship firewall
  as well as ufw).
- AC: `https://<ip>.sslip.io` shows the login page with a valid cert. Login works. The PWA installs to the
  home screen on iOS and Android. `systemctl status autocy` is active, and it survives a reboot.

**0.2 First runs**
- `autocy scrape`, then read the summary JSON. Check each source's `found/new/error` and `cost_usd`.
- AC: Bazaraki, Marketplace and Telegram channels return listings. The run's cost is about $0.10 or less, and the
  Sources page shows the run with its cost.

**0.3 Bazaraki for free (stealth browser)**
- Check whether `sources/browser.py` gets through Cloudflare from the server (log line "free browser blocked,
  using Monid" means it doesn't).
- If blocked, try in this order and stop at the first that works: (a) reuse the persistent profile and wait
  longer for the Turnstile auto-solve (`timeout_s` 60–90); (b) `headless=False` under Xvfb (`xvfb-run`);
  (c) Camoufox (Firefox-based stealth) instead of patchright; (d) Bazaraki's mobile-app API (inspect the
  Android app's traffic; look for a JSON endpoint on `bazaraki.com/api/...`). Otherwise keep the Monid
  fallback; it's cheap.
- AC: Bazaraki runs either cost $0, or the fallback is documented as the permanent path, with measured
  cost per run.

**0.4 Backfill**
- `autocy backfill` loads all ~205 Bazaraki pages once (≈$0.50 via Monid, free via the browser). Confirm that
  `?page=N` keeps working deep into the list and that the loop stops at the end.
- AC: about 12k Bazaraki cars in the DB, with sensible facet counts per brand.

**0.5 Scheduler and saved refresh**
- Set the schedule in the UI, wait for a run, save a few listings, and confirm the next run re-checks them
  (`summary.saved.checked > 0`).
- Save a real Bazaraki advert page and a real Marketplace item page as fixtures, then fix
  `bazaraki.parse_detail` and `fb_marketplace.parse_item` against them. Add tests.
- AC: a price change or sold flag on a saved listing shows in Saved (price delta badge, SOLD flag).

### Phase 1 — Telegram account (groups + discovery)

- Owner runs `autocy telegram-login` on the server (phone number + code + 2FA if set).
- Verify `_account_channel`: public groups readable without joining? If not, add an **opt-in** auto-join
  (slow: at most ~5 joins a day, random delays) and log it. Handle `FloodWaitError` by sleeping and retrying
  once, then skipping the channel for this run.
- Verify photos are saved to `/var/lib/autocy/media/telegram/...` and served at `/media/...`. Cap media size
  (delete files whose listing was purged).
- Verify `discover_with_account` (Telegram `contacts.SearchRequest`) adds relevant channels and groups.
  Tune `SEARCH_TERMS` and `looks_relevant`.
- AC: at least 10 relevant Telegram sources enabled, groups included. Telegram listings with photos appear in
  the app, and no news or rental channels stay enabled after 3 checks.

### Phase 2 — Data quality

**2.1 Images that don't expire.** Facebook and Instagram CDN URLs are signed and expire after days (`oe=`
param). For `fb_marketplace`, `fb_groups` and `instagram`, download the first image (and all images for saved
listings) to `media/<source>/<id>.jpg` when stored. Serve locally; resize to ~800px with Pillow. AC: cards
still show photos 2 weeks later.

**2.2 Richer Bazaraki fields.** List pages lack body, colour and drivetrain. When the free browser works,
fetch the detail page for **new** listings only (cap ~60 a run) and parse its attribute list. If the browser
doesn't work, do this only for saved listings (Monid cost). AC: body/colour/drivetrain filled on most new
Bazaraki listings.

**2.3 Marketplace mileage/gearbox.** These are on item pages. Fetch item pages for new listings that match a
**saved search** only (see 4.2), or for saved listings. Never fetch all of them (cost).

**2.4 Parser accuracy.** Export 200 random social listings (`telegram`, `fb_groups`, `instagram`,
`fb_marketplace`), check fields by hand, fix the top error classes in `parse.py`/`vocab.py` (model list
coverage, Greek/Russian variants, engine/price/mileage edge cases), and add each case as a test.
AC: ≥90% correct make, ≥85% correct model/year/price on that sample.

**2.5 Optional LLM extraction.** If 2.4 plateaus, add an optional extraction step for social posts that the
regex parser leaves incomplete. Use the Claude API with a small, cheap model and JSON output; cache by
message hash; enable with an env key. Estimate the cost first and get the owner's approval.

**2.6 Duplicates.** `fingerprint()` links the same car across sources (`also_on`). In search results,
collapse duplicates into one card with "also on X". Prefer the richest source, and Bazaraki on a tie.
AC: the same car posted on Bazaraki, Marketplace and Telegram appears once.

### Phase 3 — More sources

**3.1 car.cy, carmarket.cy and other classifieds.** From the server, test direct access first, then
Monid. Search for further Cyprus car classifieds and dealer aggregators (e.g. dealers' own stock pages; look
for sites with JSON-LD `Car`/`Vehicle` or sitemaps). Write one module per site with a fixture-based test.
Prefer sites with a JSON API, JSON-LD or embedded state.

**3.2 Dealer websites.** Build a generic "JSON-LD Vehicle" scraper: given a list of dealer stock URLs, extract
schema.org `Car`/`Vehicle`/`Offer` items. Discover dealers via web search ("used cars Limassol dealer" etc.)
and Google Maps business search on Monid (`dataforseo /business/listings`). Let the owner add URLs from the
Sources page (new platform `website`).

**3.3 Facebook dealer pages.** Monid `apify /apify/facebook-pages-scraper` or
`/cleansyntax/facebook-profile-posts-scraper` (check prices). Discover dealer pages via web search. Rotate a
few per run, as with groups.

**3.4 Marketplace coverage (island-wide, built).** One feed centred on Limassol with `radius=200` covers every
district (verified). Logged out, each page shows the newest ~24 items, so `fb_marketplace.scrape` splits the feed
into price bands (`minPrice`/`maxPrice`, verified to work) whenever a page is entirely newer than the previous
visit, and halves bands that still overflow (max `AUTOCY_FB_MAX_PAGES`, default 24). **Never use town slugs
Facebook doesn't know** (e.g. `paralimni`, `polis`): they silently fall back to US listings. `parse_feed`
discards any page that is mostly outside Cyprus. To do: measure on the server how many bands a typical run
needs, and whether listings without a price (excluded by bands) are being missed.

**3.5 Facebook Marketplace, logged in (only if logged-out coverage turns out too thin).** A secondary Facebook
account in a persistent browser profile on the server, scrolling the vehicles feed. This carries account-ban
risk, and datacenter IPs are suspicious to Facebook. Discuss with the owner before starting.

### Phase 4 — Reliability and operations

- **Backups:** nightly `sqlite3 .backup` to `/var/lib/autocy/backups`, keeping 7 copies.
- **Health:** the Sources page highlights any source that has failed in 3 consecutive runs. It warns when the
  Monid balance is under $2.
- **Cache** the Monid balance in `/api/status` for 5 minutes (it is currently fetched on every 8-second poll).
- **Logs:** journald is enough; make sure secrets are never logged (the Monid key is in a header, so don't
  log request headers).
- **Updates:** re-running `install.sh` updates the app. Add `autocy update` (git pull, pip install, npm build,
  restart) for convenience.
- **Run timeout:** guard each source with an overall timeout (e.g. 10 min) so one stuck source can't block the
  lock forever.
- **Single worker:** keep uvicorn at one worker (the scheduler and lock are in-process).

### Phase 5 — UX polish (keep it simple and aesthetic)

- "New since your last visit" divider or badge on the search feed.
- Saved searches: name a filter set and open it in one tap (also needed for 4.2/2.3).
- Notes on saved listings (the DB column `saved.note` exists, but there is no UI yet).
- Compare 2–3 saved cars side by side.
- Share button (Web Share API) with the original link.
- Pull-to-refresh on the feed (reload from the DB, not a new scrape).
- Empty and loading states for every tab; a skeleton is already in place.
- Accessibility: focus states, labels, contrast in both themes.

### Phase 6 — Notifications (after the beta is stable)

- Web Push with VAPID keys: the service worker is `vite-plugin-pwa` (generateSW). Switch to injectManifest
  for a custom push handler. Backend: store subscriptions; after each run, send pushes for (a) saved listings
  with a price change or sold, and (b) new listings matching saved searches.
- iOS only delivers push to PWAs added to the home screen (iOS 16.4+). Document this in the UI.
- AC: a price drop on a saved car produces a push on the owner's phone within one run.

### Phase 7 — Viber (experiment)

- Viber has no API for reading communities. Approach: run Viber Desktop (Linux) on the server under Xvfb,
  logged in with a spare phone number that has joined Cyprus car communities. Read new messages from its
  local SQLite database (`~/.ViberPC/<number>/viber.db`) and feed them through
  `telegram.message_to_listing`-style parsing (generalise it into a `social_text_to_listing`).
- Risks: against Viber's terms (the number may be banned), fragile DB schema, 2 GB RAM. Get the owner's
  go-ahead and a spare number before starting.

### Phase 8 — Native app (later)

- Wrap the PWA with Capacitor (iOS and Android), pointing at the server URL. Add native push via
  FCM/APNs if web push on iOS is not good enough.

---

## 6. Cost model (keep it in this range)

| Item | Per run (incremental) | Notes |
|---|---|---|
| Bazaraki | $0 (browser) or ~$0.005–0.01 (1–4 pages via Monid) | backfill once ≈ $0.50 |
| Marketplace | $0.0025 (1 island-wide page) up to ~$0.06 (24 pages, first run or busy periods) | splits only when needed |
| FB groups | ~$0.09 (4 groups × 8 posts, rotating) | biggest variable cost |
| Instagram | ~$0.035 (3 accounts/hashtags × 8 posts, rotating) | |
| Telegram | $0 | |
| Discovery | ~$0.011 a week | |
| **Total** | **≈ $0.05–0.12 per run** → **$3–15/month** at up to 5 runs/day | plus server €4.38/mo |

No hard cap (owner's choice). If a cap is ever wanted, set `AUTOCY_MONID_BUDGET`; sources then run in order
and stop when it is reached. Rotation sizes are set in `social.py` (`per_run`, `posts`).

---

## 7. Known issues and gotchas

- Facebook and Instagram image URLs expire (see 2.1).
- The Nicosia Marketplace page is about half northern listings; all are filtered, so yield per page is lower.
- Marketplace sellers type junk prices (1, 111111, phone numbers). `plausible_price` rejects these; keep it.
- Bazaraki `published` is relative ("10 minutes ago"), so `posted_at` is approximate.
- The `@CyprusCarsSaleRent` Telegram channel mixes rentals; the per-post `NOT_FOR_SALE` filter handles them.
- Discovery relevance is title-based. Loose matches (e.g. a general community group) get auto-disabled after 3
  checks with zero car ads.
- `include_unknown` defaults to on (social posts often lack gearbox/colour). Make and model filters never
  include unknowns.
- The cookie is `secure=True`, so local `http://` development only works without `AUTOCY_PASSWORD`.
- `.claude/hooks/session-start.sh` registers a placeholder Monid key for Claude Code cloud sessions (the
  real key is injected by that environment's proxy). It does nothing on the server.
- Test fixtures contain real public listing data from Oct 2026 (private repo, personal use). Don't add more
  personal data than a parser test needs.

---

## 8. Open questions for the owner

1. Is the free Bazaraki path worth more effort if it's blocked, given that the Monid fallback costs about $1–3 a month?
2. Facebook Marketplace logged in (3.5): acceptable risk to a secondary Facebook account if logged-out
   coverage is too thin?
3. LLM extraction (2.5): OK to add a small Claude API cost for better parsing of social posts?
4. Viber (Phase 7): provide a spare phone number when ready.
5. Domain name instead of `sslip.io`? (Set `DOMAIN=` when running `install.sh`.)
