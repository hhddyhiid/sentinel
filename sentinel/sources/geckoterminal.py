"""GeckoTerminal public API - fallback for onchain pool facts.

Coingecko's ``/onchain/...`` endpoints reuse this data but require an API key.
When a run has no key (or the key's plan refuses the call), the agent asks
GeckoTerminal directly and labels the resulting evidence as a fallback source,
so the memo never implies Coingecko supplied something it did not.
"""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..transport import HttpResponse, Transport, classify_error
from .coingecko import SourceMeta, _as_float, _as_int, _normalize_pool


class GeckoTerminalClient:
    SOURCE = "GeckoTerminal"

    def __init__(self, transport: Transport, settings, clock=None) -> None:
        self.transport = transport
        self.settings = settings
        self._clock = clock

    def _get(self, path: str, params: dict[str, Any] | None = None) -> tuple[Any, SourceMeta]:
        url = f"{self.settings.geckoterminal_base_url}{path}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            url = f"{url}?{urllib.parse.urlencode(clean)}"
        resp: HttpResponse = self.transport.request(
            "GET", url, {"Accept": "application/json", "Accept-Version": "v2"}
        )
        if resp.status >= 400:
            classify_error(resp)
        from ..clock import now_iso

        meta = SourceMeta(source=self.SOURCE, endpoint=path, url=url, as_of=now_iso(self._clock) if self._clock else now_iso())
        return resp.json(), meta

    def _now(self) -> str:
        from ..clock import now_iso

        return now_iso(self._clock) if self._clock else now_iso()

    def token(self, network: str, address: str) -> tuple[dict[str, Any], SourceMeta]:
        payload, meta = self._get(f"/networks/{network}/tokens/{address}")
        attributes = ((payload or {}).get("data") or {}).get("attributes") or {}
        return (
            {
                "address": attributes.get("address") or address,
                "name": attributes.get("name"),
                "symbol": attributes.get("symbol"),
                "price_usd": _as_float(attributes.get("price_usd")),
                "fdv_usd": _as_float(attributes.get("fdv_usd")),
                "total_reserve_in_usd": _as_float(attributes.get("total_reserve_in_usd")),
                "total_supply": _as_float(attributes.get("total_supply")),
                "holders": _as_int(attributes.get("holders")),
                "coingecko_coin_id": attributes.get("coingecko_coin_id"),
            },
            meta,
        )

    def token_pools(self, network: str, address: str, page: int = 1) -> tuple[list[dict[str, Any]], SourceMeta]:
        payload, meta = self._get(f"/networks/{network}/tokens/{address}/pools", {"page": page})
        return [_normalize_pool(item) for item in (payload or {}).get("data") or []], meta

    def pool(self, network: str, pool_address: str) -> tuple[dict[str, Any], SourceMeta]:
        payload, meta = self._get(f"/networks/{network}/pools/{pool_address}")
        return _normalize_pool((payload or {}).get("data") or {}), meta

    def new_pools(self, network: str, page: int = 1) -> tuple[list[dict[str, Any]], SourceMeta]:
        payload, meta = self._get(f"/networks/{network}/new_pools", {"page": page})
        return [_normalize_pool(item) for item in (payload or {}).get("data") or []], meta
