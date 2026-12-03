"""Solana JSON-RPC client - the onchain half of the agent.

Only read-only, unauthenticated methods are used; no wallet, no key, no
transaction is ever created:

* ``getAccountInfo`` (jsonParsed) - mint authority, freeze authority, decimals
* ``getTokenSupply``              - supply as the chain sees it
* ``getTokenLargestAccounts``     - top token accounts (holder concentration)

The public endpoint throttles individual methods, so a 429 is reported as
``RateLimited`` and the agent records "unavailable" instead of guessing.  That
call is made once (``JSON_RPC_RETRY_POLICY``): a method-level throttle does not
clear by waiting out its ``Retry-After``, so retrying only turns a degraded
memo into a slow one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..errors import RateLimited, RpcError
from ..transport import HttpResponse, JSON_RPC_RETRY_POLICY, Transport


@dataclass
class MintInfo:
    decimals: int | None
    supply_raw: int | None
    mint_authority: str | None
    freeze_authority: str | None
    is_initialized: bool | None
    program: str | None
    slot: int | None

    @property
    def supply_tokens(self) -> float | None:
        if self.supply_raw is None or self.decimals is None:
            return None
        return self.supply_raw / (10**self.decimals)


@dataclass
class TokenSupply:
    amount_raw: int | None
    decimals: int | None
    ui_amount: float | None


class SolanaRpcClient:
    SOURCE = "Solana RPC"

    def __init__(self, transport: Transport, settings, clock=None) -> None:
        self.transport = transport
        self.settings = settings
        self._clock = clock
        self._next_id = 0

    # ------------------------------------------------------------------ #
    def _rpc(self, method: str, params: list[Any]) -> tuple[Any, dict[str, Any]]:
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        resp: HttpResponse = self.transport.request(
            "POST",
            self.settings.solana_rpc_url,
            {"Content-Type": "application/json", "Accept": "application/json"},
            payload,
            policy=JSON_RPC_RETRY_POLICY,
        )
        if resp.status >= 400:
            if resp.status == 429:
                raise RateLimited(resp.status, resp.url, resp.text[:300])
            raise RpcError(resp.status, resp.text[:200], method)
        data = resp.json() or {}
        error = data.get("error")
        if error:
            code = int(error.get("code", 0))
            message = str(error.get("message", ""))
            if code == 429 or "rate" in message.lower() or "too many requests" in message.lower():
                raise RateLimited(code or 429, self.settings.solana_rpc_url, message)
            raise RpcError(code, message, method)
        result = data.get("result")
        # ``getHealth`` answers with the string "ok" and most other methods answer
        # with an object, so the context is read only when there is a mapping.
        context = result.get("context") if isinstance(result, dict) else None
        meta = {"method": method, "slot": (context or {}).get("slot")}
        return result, meta

    def _now(self) -> str:
        from ..clock import now_iso

        return now_iso(self._clock) if self._clock else now_iso()

    # ------------------------------------------------------------------ #
    def get_mint_info(self, mint: str) -> tuple[MintInfo | None, dict[str, Any]]:
        result, meta = self._rpc("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
        meta["endpoint"] = "getAccountInfo"
        meta["as_of"] = self._now()
        value = (result or {}).get("value") if isinstance(result, dict) else None
        if not value:
            return None, meta
        data = value.get("data") or {}
        parsed = (data.get("parsed") or {}) if isinstance(data, dict) else {}
        info = parsed.get("info") or {}
        if parsed.get("type") not in (None, "mint"):
            raise RpcError(-1, f"account is a {parsed.get('type')}, not an SPL mint", "getAccountInfo")
        info_out = MintInfo(
            decimals=_int(info.get("decimals")),
            supply_raw=_int(info.get("supply")),
            mint_authority=info.get("mintAuthority"),
            freeze_authority=info.get("freezeAuthority"),
            is_initialized=info.get("isInitialized"),
            program=data.get("program") if isinstance(data, dict) else None,
            slot=meta.get("slot"),
        )
        return info_out, meta

    def get_token_supply(self, mint: str) -> tuple[TokenSupply | None, dict[str, Any]]:
        result, meta = self._rpc("getTokenSupply", [mint])
        meta["endpoint"] = "getTokenSupply"
        meta["as_of"] = self._now()
        value = (result or {}).get("value") if isinstance(result, dict) else None
        if not value:
            return None, meta
        return (
            TokenSupply(
                amount_raw=_int(value.get("amount")),
                decimals=_int(value.get("decimals")),
                ui_amount=_float(value.get("uiAmount")),
            ),
            meta,
        )

    def get_largest_accounts(self, mint: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        result, meta = self._rpc("getTokenLargestAccounts", [mint])
        meta["endpoint"] = "getTokenLargestAccounts"
        meta["as_of"] = self._now()
        rows = []
        for item in ((result or {}).get("value") or []) if isinstance(result, dict) else []:
            rows.append(
                {
                    "address": item.get("address"),
                    "amount_raw": _int(item.get("amount")),
                    "ui_amount": _float(item.get("uiAmount")),
                }
            )
        return rows, meta

    def get_health(self) -> bool:
        result, _ = self._rpc("getHealth", [])
        return result == "ok"


def _float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    number = _float(value)
    return None if number is None else int(number)


def describe_request(method: str, target: str) -> str:
    return json.dumps({"method": method, "target": target})
