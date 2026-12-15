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
    sub.add_parser("backfill", help="full sweep of Bazaraki and Marketplace now (all current listings)")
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
        from . import scrape

        result = asyncio.run(scrape.run(db, "backfill", ["bazaraki", "fb_marketplace"], force_sweep=True))
        print(json.dumps(result, indent=2, ensure_ascii=False))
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
            from .sources.telegram import app_keys

            if not all(app_keys()):
                raise SystemExit("Set TELEGRAM_API_ID and TELEGRAM_API_HASH in the env file first.")
            client = _client()
            await client.start()  # asks for phone number, login code and 2FA password
            me = await client.get_me()
            print(f"Logged in as {me.first_name} (@{me.username}). Session saved to {config.telegram_session}")
            await client.disconnect()

        asyncio.run(login())


if __name__ == "__main__":
    main()
