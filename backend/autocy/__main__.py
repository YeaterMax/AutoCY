"""Command line: python -m autocy <command>."""

import argparse
import asyncio
import json
import logging

from .config import config


def main() -> None:
    p = argparse.ArgumentParser(prog="autocy")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the web app + scheduler")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    r = sub.add_parser("scrape", help="run one scrape now")
    r.add_argument("--source", action="append", help="only this source (repeatable)")
    b = sub.add_parser("backfill", help="load older Bazaraki pages once (search covers all current ads)")
    b.add_argument("--pages", type=int, default=210)
    sub.add_parser("discover", help="look for new channels/groups now")
    sub.add_parser("telegram-login", help="log in the Telegram account (interactive)")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config.data_dir.mkdir(parents=True, exist_ok=True)

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("autocy.api:app", host=args.host, port=args.port, proxy_headers=True)
        return

    from .db import DB

    db = DB(config.db_path)
    if args.cmd == "scrape":
        from . import scrape

        print(json.dumps(asyncio.run(scrape.run(db, "cli", args.source)), indent=2, ensure_ascii=False))
    elif args.cmd == "backfill":
        asyncio.run(_backfill(db, args.pages))
    elif args.cmd == "discover":
        from . import discovery
        from .monid import Monid
        from .sources.base import Context

        async def go():
            m = Monid(config.monid_budget)
            try:
                n = await discovery.discover(Context(db=db, monid=m), force=True)
                print(f"{n} new sources, cost ${m.spent:.3f}")
            finally:
                await m.close()

        asyncio.run(go())
    elif args.cmd == "telegram-login":
        from .sources.telegram import _client

        async def login():
            if not (config.telegram_api_id and config.telegram_api_hash):
                raise SystemExit("Set TELEGRAM_API_ID and TELEGRAM_API_HASH in the env file first.")
            client = _client()
            await client.start()  # asks for phone number, login code and 2FA password
            me = await client.get_me()
            print(f"Logged in as {me.first_name} (@{me.username}). Session saved to {config.telegram_session}")
            await client.disconnect()

        asyncio.run(login())


async def _backfill(db, pages: int) -> None:
    from .monid import BudgetExceeded, Monid
    from .sources import bazaraki, browser
    from .sources.base import Context

    m = Monid(budget_usd=max(config.monid_budget, 0.003 * pages + 0.05))
    ctx = Context(db=db, monid=m)
    use_browser = config.bazaraki_browser
    total = 0
    try:
        for page in range(1, pages + 1):
            url = bazaraki.LIST_URL + (f"?page={page}" if page > 1 else "")
            try:
                listings = bazaraki.parse_page(await bazaraki._fetch(ctx, url, use_browser))
            except BudgetExceeded:
                break
            use_browser = use_browser and browser.last_ok
            if not listings:
                break
            for l in listings:
                db.upsert(l)
            total += len(listings)
            print(f"page {page}: {len(listings)} ads (total {total}, cost ${m.spent:.3f})", flush=True)
    finally:
        await browser.close()
        await m.close()


if __name__ == "__main__":
    main()
