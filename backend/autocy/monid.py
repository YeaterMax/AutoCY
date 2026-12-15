"""Minimal async client for the Monid API (same calls the `monid` CLI makes)."""

import asyncio
import json
import logging
from typing import Any, Optional

import httpx

from .config import config

log = logging.getLogger(__name__)

TERMINAL = {"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}


class MonidError(RuntimeError):
    pass


class BudgetExceeded(MonidError):
    pass


def key_path():
    return config.data_dir / "monid.json"


def api_key() -> str:
    """The Monid key: from the env file, or as entered in the app."""
    if config.monid_key:
        return config.monid_key
    try:
        return str(json.loads(key_path().read_text())["key"])
    except (OSError, ValueError, KeyError):
        return ""


def save_key(key: str) -> None:
    path = key_path()
    path.write_text(json.dumps({"key": key.strip()}))
    path.chmod(0o600)


class Monid:
    def __init__(self, budget_usd: Optional[float] = None):
        self.budget = budget_usd
        self.spent = 0.0
        headers = {"Authorization": f"Bearer {api_key() or 'injected-by-proxy'}"}
        self.http = httpx.AsyncClient(base_url=config.monid_url, headers=headers, timeout=60,
                                      verify=config.ca_bundle or True)

    async def close(self) -> None:
        await self.http.aclose()

    async def _request(self, method: str, path: str, json: Optional[dict] = None) -> dict:
        r = await self.http.request(method, path, json=json)
        try:
            data = r.json()
        except ValueError:
            raise MonidError(f"{path}: HTTP {r.status_code} {r.text[:200]}")
        if r.status_code == 401:
            raise MonidError("Monid rejected the key: check it on the Sources page (Costs)")
        if r.status_code >= 400:
            msg = (data.get("error") or {}).get("message") or data.get("message") or r.status_code
            raise MonidError(f"{path}: {msg}")
        return data

    async def balance(self) -> float:
        data = await self._request("GET", "/v1/wallet/balance")
        return float(data["balance"]["value"])

    async def run(self, provider: str, endpoint: str, *, body: Optional[dict] = None,
                  query: Optional[dict] = None, estimate: float = 0.01, timeout: float = 240) -> Any:
        """Start a run, wait for it, and return its output (downloading it if stored remotely)."""
        if not api_key():
            raise MonidError("no Monid key yet: add it on the Sources page (Costs)")
        if self.budget is not None and self.spent + estimate > self.budget:
            raise BudgetExceeded(f"Monid budget of ${self.budget:.2f} for this run reached")
        payload: dict[str, Any] = {"provider": provider, "endpoint": endpoint}
        inputs = {k: v for k, v in (("body", body), ("queryParams", query)) if v}
        if inputs:
            payload["input"] = inputs
        run = await self._request("POST", "/v1/run", payload)
        run_id = run["runId"]
        waited, delay = 0.0, 3.0
        while run.get("status") not in TERMINAL:
            if waited > timeout:
                raise MonidError(f"{provider}{endpoint}: timed out after {timeout:.0f}s (run {run_id})")
            await asyncio.sleep(delay)
            waited += delay
            delay = min(delay * 1.5, 10)
            run = await self._request("GET", f"/v1/runs/{run_id}")
        if not run.get("cost"):
            run = await self._request("GET", f"/v1/runs/{run_id}")
        cost = (run.get("cost") or {}).get("value")
        self.spent += float(cost) if cost is not None else estimate
        if run["status"] != "COMPLETED":
            raise MonidError(f"{provider}{endpoint}: run {run_id} {run['status']}")
        status = (run.get("providerResponse") or {}).get("httpStatus")
        if status and status >= 400:
            raise MonidError(f"{provider}{endpoint}: upstream HTTP {status}")
        output = run.get("output")
        link = isinstance(output, dict) and (output.get("data") or {}).get("download_link")
        if link:
            r = await self.http.get(link, headers={"Authorization": ""}, timeout=120)
            r.raise_for_status()
            output = r.json()
        return output

    async def fetch_html(self, url: str, *, wait_ms: int = 3000) -> str:
        """Fetch a fully rendered page through anti-bot proxies (cheapest reliable option first)."""
        errors = []
        try:
            out = await self.run("context.dev", "/web/scrape/html", estimate=0.003,
                                 query={"url": url, "waitForMs": wait_ms, "maxAgeMs": 0, "timeoutMS": 90000})
            if out and out.get("html"):
                return out["html"]
            errors.append("context.dev: empty page")
        except BudgetExceeded:
            raise
        except MonidError as e:
            errors.append(str(e))
        out = await self.run("mrscraper", "/scrape/html", estimate=0.01,
                             body={"url": url, "proxyCountry": "cy", "geoCode": "cy"})
        html = (out or {}).get("html") or ""
        if not html:
            raise MonidError(f"could not fetch {url}: {'; '.join(errors)}")
        return html
