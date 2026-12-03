"""Test helpers: an in-memory transport and a settings object with no surprises."""

from __future__ import annotations

import json
from typing import Any

from sentinel.config import Settings, Thresholds
from sentinel.transport import FixtureTransport, HttpResponse


def settings(**overrides: Any) -> Settings:
    base = Settings(
        coingecko_api_key="",
        coingecko_plan="public",
        coingecko_base_url="https://api.coingecko.com/api/v3",
        geckoterminal_base_url="https://api.geckoterminal.com/api/v2",
        solana_rpc_url="https://rpc.test",
        network="solana",
        http_retries=0,
        http_backoff=0.0,
        thresholds=Thresholds(),
    )
    return Settings(**{**base.__dict__, **overrides})


def cg_url(path: str) -> str:
    return f"https://api.coingecko.com/api/v3/path".replace("/path", path)


def gt_url(path: str) -> str:
    return f"https://api.geckoterminal.com/api/v2{path}"


def resp(status: int, body: Any) -> dict:
    return {"status": status, "body": body}


def rpc(method: str, params: list, status: int = 200, result: Any = None, error: dict | None = None) -> dict:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result
    return {"method": "POST", "url": "https://rpc.test", "request": {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, "status": status, "body": body}


def transport(responses: list[dict]) -> FixtureTransport:
    return FixtureTransport(responses, name="test")


class FakeSession:
    """A session that replays (status, body, headers) triples in order."""

    def __init__(self, answers: list[tuple[int, bytes, dict]]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, url: str, headers: dict, data: bytes | None):
        self.calls.append((method, url))
        if not self.answers:
            raise AssertionError("FakeSession ran out of answers")
        return self.answers.pop(0)


def json_response(payload: Any, status: int = 200, headers: dict | None = None) -> tuple[int, bytes, dict]:
    return status, json.dumps(payload).encode(), headers or {}


def coin_payload(coin_id: str = "bonk", symbol: str = "bonk", name: str = "Bonk") -> dict:
    return {"id": coin_id, "symbol": symbol, "name": name, "last_updated": "2026-12-03T04:00:00Z"}


def market_payload(price: float = 0.00000213, change24: float = -0.96, change7: float = -2.78) -> dict:
    return {
        "id": "bonk",
        "symbol": "bonk",
        "name": "Bonk",
        "market_cap_rank": 55,
        "market_data": {
            "current_price": {"usd": price},
            "market_cap": {"usd": 187_420_000.0},
            "fully_diluted_valuation": {"usd": 187_420_000.0},
            "total_volume": {"usd": 18_940_000.0},
            "price_change_percentage_24h": change24,
            "price_change_percentage_7d": change7,
            "price_change_percentage_30d": -12.5,
            "ath": {"usd": 0.00007417},
            "ath_change_percentage": {"usd": -97.1},
            "last_updated": "2026-12-03T04:00:00Z",
        },
    }


def gt_token_payload(address: str, name: str = "Post-Quantum Cat", symbol: str = "PQC", reserve: float | None = 1698.9) -> dict:
    return {
        "data": {
            "id": f"solana_{address}",
            "type": "token",
            "attributes": {
                "address": address,
                "name": name,
                "symbol": symbol,
                "price_usd": "0.0000021345",
                "total_reserve_in_usd": None if reserve is None else str(reserve),
                "total_supply": None,
                "holders": None,
            },
        }
    }


def gt_pools_payload(address: str, pool_address: str = "POOL111", reserve: float = 1698.9, created: str = "2026-12-03T04:47:30Z") -> dict:
    return {
        "data": [
            {
                "id": f"solana_{pool_address}",
                "type": "pool",
                "attributes": {
                    "address": pool_address,
                    "name": "PQC / SOL",
                    "base_token_price_usd": "0.0000021345",
                    "reserve_in_usd": str(reserve),
                    "pool_created_at": created,
                    "price_change_percentage": {"h24": "-18.06"},
                    "volume_usd": {"h24": "2081.30"},
                    "transactions": {"h24": {"buys": 36, "sells": 30, "unique_traders": 33}},
                },
                "relationships": {"base_token": {"data": {"id": f"solana_{address}"}}},
            }
        ]
    }


def mint_account_payload(mint: str, mint_authority: str | None = None, freeze_authority: str | None = None, supply: str = "1000000000000000", decimals: int = 6, slot: int = 1) -> dict:
    return {
        "context": {"slot": slot},
        "value": {
            "data": {
                "parsed": {
                    "info": {
                        "decimals": decimals,
                        "supply": supply,
                        "mintAuthority": mint_authority,
                        "freezeAuthority": freeze_authority,
                        "isInitialized": True,
                    },
                    "type": "mint",
                },
                "program": "spl-token",
            },
            "owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        },
    }


def largest_accounts_payload(amounts: list[float], decimals: int = 6, slot: int = 1) -> dict:
    return {
        "context": {"slot": slot},
        "value": [
            {"address": f"acct{i}", "amount": str(int(a * 10**decimals)), "decimals": decimals, "uiAmount": a}
            for i, a in enumerate(amounts)
        ],
    }
