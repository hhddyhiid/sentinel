"""Coingecko API client - the primary data source of this agent.

Endpoints used (all REST v3):

* ``/coins/{platform}/contract/{address}``  token resolution by contract
* ``/coins/{id}``                           market data for an indexed coin
* ``/coins/{id}/market_chart``              7-day price history
* ``/onchain/networks/{network}/tokens/{address}``       onchain token stats
* ``/onchain/networks/{network}/tokens/{address}/pools`` top pools

The onchain ("GeckoTerminal under the hood") endpoints need an API key; the
client surfaces that as ``PlanNotAllowed`` so the agent can fall back instead of
inventing a number.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from ..transport import HttpResponse, Transport, classify_error


@dataclass
class SourceMeta:
    """Where a fact came from - copied into the evidence ledger verbatim."""

    source: str
    endpoint: str
    url: str
    as_of: str
    extra: dict[str, Any] = field(default_factory=dict)


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    number = _as_float(value)
    return None if number is None else int(number)


class CoingeckoClient:
    SOURCE = "CoinGecko"

    def __init__(self, transport: Transport, settings, clock=None) -> None:
        self.transport = transport
        self.settings = settings
        self._clock = clock

    # ------------------------------------------------------------------ #
    # plumbing
    # ------------------------------------------------------------------ #
    def _url(self, path: str, params: dict[str, Any] | None = None) -> str:
        url = f"{self.settings.coingecko_base_url}{path}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            url = f"{url}?{urllib.parse.urlencode(clean)}"
        return url

    def _get(self, path: str, params: dict[str, Any] | None = None) -> tuple[Any, SourceMeta]:
        url = self._url(path, params)
        resp: HttpResponse = self.transport.request("GET", url, self.settings.coingecko_auth_headers())
        if resp.status >= 400:
            classify_error(resp)
        payload = resp.json()
        meta = SourceMeta(source=self.SOURCE, endpoint=path, url=url, as_of=self._now())
        return payload, meta

    def _now(self) -> str:
        from ..clock import now_iso

        return now_iso(self._clock) if self._clock else now_iso()

    # ------------------------------------------------------------------ #
    # endpoints
    # ------------------------------------------------------------------ #
    def ping(self) -> bool:
        payload, _ = self._get("/ping")
        return bool(payload and "gecko_says" in payload)

    def coin_by_contract(self, platform: str, address: str) -> tuple[dict[str, Any] | None, SourceMeta | None]:
        """Resolve a contract address to a Coingecko coin id.  ``None`` = unlisted."""
        from ..errors import NotFound

        try:
            payload, meta = self._get(f"/coins/{platform}/contract/{address}")
        except NotFound:
            return None, None
        if not isinstance(payload, dict) or "id" not in payload:
            return None, None
        coin = {
            "id": payload.get("id"),
            "symbol": (payload.get("symbol") or "").upper(),
            "name": payload.get("name") or "",
            "platform": platform,
            "address": address,
            "categories": payload.get("categories") or [],
            "last_updated": payload.get("last_updated"),
            # The contract lookup already returns the full coin object, market_data
            # included.  Using it saves a second call and one chance of a 429.
            "market": market_from_payload(payload) if payload.get("market_data") else None,
        }
        return coin, meta

    def coin_market(self, coin_id: str) -> tuple[dict[str, Any], SourceMeta]:
        payload, meta = self._get(
            f"/coins/{coin_id}",
            {
                "localization": "false",
                "tickers": "false",
                "market_data": "true",
                "community_data": "false",
                "developer_data": "false",
                "sparkline": "false",
            },
        )
        return market_from_payload(payload or {}), meta

    def market_chart(self, coin_id: str, days: int = 7, interval: str = "daily") -> tuple[list[tuple[int, float]], SourceMeta]:
        payload, meta = self._get(
            f"/coins/{coin_id}/market_chart",
            {"vs_currency": "usd", "days": str(days), "interval": interval},
        )
        points: list[tuple[int, float]] = []
        for row in (payload or {}).get("prices") or []:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                price = _as_float(row[1])
                if price is not None:
                    points.append((int(row[0]), price))
        return points, meta

    def onchain_token(self, network: str, address: str) -> tuple[dict[str, Any], SourceMeta]:
        payload, meta = self._get(f"/onchain/networks/{network}/tokens/{address}")
        attributes = ((payload or {}).get("data") or {}).get("attributes") or {}
        out = {
            "address": attributes.get("address") or address,
            "name": attributes.get("name"),
            "symbol": attributes.get("symbol"),
            "price_usd": _as_float(attributes.get("price_usd")),
            "fdv_usd": _as_float(attributes.get("fdv_usd")),
            "total_reserve_in_usd": _as_float(attributes.get("total_reserve_in_usd")),
            "total_supply": _as_float(attributes.get("total_supply")),
            "holders": _as_int(attributes.get("holders")),
            "coingecko_coin_id": attributes.get("coingecko_coin_id"),
        }
        return out, meta

    def onchain_pools(self, network: str, address: str, page: int = 1) -> tuple[list[dict[str, Any]], SourceMeta]:
        payload, meta = self._get(f"/onchain/networks/{network}/tokens/{address}/pools", {"page": page})
        pools = []
        for item in (payload or {}).get("data") or []:
            pools.append(_normalize_pool(item))
        return pools, meta


def market_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Market fields of a /coins/{id} or /coins/{platform}/contract/{address} answer."""
    market = (payload or {}).get("market_data") or {}
    price = market.get("current_price") or {}
    return {
        "id": payload.get("id"),
        "symbol": (payload.get("symbol") or "").upper(),
        "name": payload.get("name") or "",
        "price_usd": _as_float(price.get("usd")),
        "market_cap_usd": _as_float((market.get("market_cap") or {}).get("usd")),
        "fdv_usd": _as_float((market.get("fully_diluted_valuation") or {}).get("usd")),
        "volume_24h_usd": _as_float((market.get("total_volume") or {}).get("usd")),
        "change_24h_pct": _as_float(market.get("price_change_percentage_24h")),
        "change_7d_pct": _as_float(market.get("price_change_percentage_7d")),
        "change_30d_pct": _as_float(market.get("price_change_percentage_30d")),
        "ath_usd": _as_float((market.get("ath") or {}).get("usd")),
        "ath_change_pct": _as_float((market.get("ath_change_percentage") or {}).get("usd")),
        "market_cap_rank": _as_int(payload.get("market_cap_rank")),
        "last_updated": market.get("last_updated") or payload.get("last_updated"),
    }


def _normalize_pool(item: dict[str, Any]) -> dict[str, Any]:
    attributes = (item or {}).get("attributes") or {}
    relationships = (item or {}).get("relationships") or {}
    base = ((relationships.get("base_token") or {}).get("data") or {}).get("id", "")
    return {
        "address": attributes.get("address") or (item or {}).get("id", ""),
        "name": attributes.get("name") or "",
        "base_token_id": base,
        "price_usd": _as_float(attributes.get("base_token_price_usd")),
        "reserve_usd": _as_float(attributes.get("reserve_in_usd")),
        "fdv_usd": _as_float(attributes.get("fdv_usd")),
        "market_cap_usd": _as_float(attributes.get("market_cap_usd")),
        "pool_created_at": attributes.get("pool_created_at"),
        "change_24h_pct": _as_float((attributes.get("price_change_percentage") or {}).get("h24")),
        "volume_24h_usd": _as_float((attributes.get("volume_usd") or {}).get("h24")),
        "transactions_24h": attributes.get("transactions", {}).get("h24") or {},
    }
