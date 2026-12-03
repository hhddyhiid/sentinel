"""Collect the backtest cases from the live providers (network, no key needed).

Sampling, stated plainly so the numbers can be read for what they are:

1. ``/coins/list`` gives every coin that lives **only** on Solana (a coin that also
   exists on Ethereum is a bridged asset here, and its Solana "all-time high" is a
   thin early print — those are excluded);
2. ``/coins/markets`` gives the price history summary for those coins;
3. the sample keeps the most drawn-down half and the least drawn-down half, so both
   labels are represented instead of only survivors;
4. for each mint, GeckoTerminal (token + pools) and a public Solana RPC supply the
   facts the rules read.

Two Coingecko calls for the whole sample, four calls per case on the other providers.
Cases are cached under ``backtest/.cache/``.

    python3 scripts/build_backtest.py --limit 8 --offset 0
    python3 scripts/build_backtest.py --report
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sentinel.backtest import evaluate, label_for, render_report  # noqa: E402
from sentinel.clock import hours_between, now_iso  # noqa: E402
from sentinel.config import Settings  # noqa: E402
from sentinel.errors import HttpError, RateLimited  # noqa: E402
from sentinel.sources.coingecko import CoingeckoClient  # noqa: E402
from sentinel.sources.geckoterminal import GeckoTerminalClient  # noqa: E402
from sentinel.sources.solana import SolanaRpcClient  # noqa: E402
from sentinel.transport import HttpResponse, RequestsTransport  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(REPO, "backtest", ".cache")
CASES = os.path.join(REPO, "backtest", "cases.json")
REPORT = os.path.join(REPO, "backtest", "report.md")
SAMPLE = os.path.join(CACHE, "sample.json")

# Stablecoins, liquid-staking receipts and tokenised funds: their drawdown is a peg
# question, not a survival question.
SKIP_SYMBOLS = {
    "usdt", "usdc", "usds", "usde", "dai", "fdusd", "pyusd", "wbtc", "weth", "cbbtc",
    "wsteth", "stsol", "msol", "bsol", "jitosol", "usdg", "usdh", "eurc", "usd1", "dsol",
    "apyusd", "susde", "usdy", "usd0", "usdgo", "hyusd", "usx", "lusd", "usdt0",
    "sol", "jupSOL".lower(), "inf", "spyx", "tslax", "nvdax", "qqqx", "crclx", "gldx",
}


class SlowTransport:
    """Politeness wrapper: one request every ``delay`` seconds."""

    def __init__(self, inner, delay: float) -> None:
        self.inner = inner
        self.delay = delay

    def request(self, method: str, url: str, headers, json_body=None) -> HttpResponse:
        time.sleep(self.delay)
        return self.inner.request(method, url, headers, json_body)


class Clients:
    def __init__(self, settings: Settings, transport) -> None:
        self.settings = settings
        self.cg = CoingeckoClient(transport, settings)
        self.gt = GeckoTerminalClient(transport, settings)
        self.sol = SolanaRpcClient(transport, settings)
        self.clock = lambda: datetime.now(timezone.utc)


def native_mints(cg: CoingeckoClient) -> dict[str, str]:
    payload, _ = cg._get("/coins/list", {"include_platform": "true"})  # noqa: SLF001
    out: dict[str, str] = {}
    for coin in payload or []:
        platforms = {key: value for key, value in (coin.get("platforms") or {}).items() if value}
        if set(platforms) == {"solana"}:
            out[coin["id"]] = platforms["solana"]
    return out


def market_rows(cg: CoingeckoClient, pages: int = 2) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        try:
            payload, _ = cg._get(  # noqa: SLF001
                "/coins/markets",
                {"vs_currency": "usd", "category": "solana-ecosystem", "order": "market_cap_desc",
                 "per_page": 250, "page": page, "price_change_percentage": "24h,7d"},
            )
        except RateLimited:
            print(f"  markets page {page}: rate limited, continuing with what we have")
            break
        rows.extend(payload or [])
    return rows


def build_sample(cg: CoingeckoClient, target: int) -> list[dict[str, Any]]:
    natives = native_mints(cg)
    rows = market_rows(cg)
    eligible = [
        {
            "id": row["id"],
            "mint": natives[row["id"]],
            "symbol": (row.get("symbol") or "").upper(),
            "name": row.get("name"),
            "ath_change_pct": row.get("ath_change_percentage"),
            "price_usd": row.get("current_price"),
            "market_cap_usd": row.get("market_cap"),
            "volume_24h_usd": row.get("total_volume"),
            "change_24h_pct": row.get("price_change_percentage_24h_in_currency") or row.get("price_change_percentage_24h"),
        }
        for row in rows
        if row.get("id") in natives
        and (row.get("symbol") or "").lower() not in SKIP_SYMBOLS
        and "usd" not in (row.get("symbol") or "").lower()
        and (row.get("symbol") or "").upper() not in {"CASH", "INF"}
        and row.get("ath_change_percentage") is not None
    ]
    eligible.sort(key=lambda row: row["ath_change_pct"])
    half = max(1, target // 2)
    down = eligible[:half]
    up = [row for row in reversed(eligible) if row not in down][: target - len(down)]
    return down + up


def collect(case: dict[str, Any], clients: Clients, observed_at: str) -> dict[str, Any]:
    mint = case["mint"]
    record: dict[str, Any] = {
        "mint": mint,
        "coin_id": case["id"],
        "symbol": case["symbol"],
        "name": case.get("name"),
        "observed_at": observed_at,
        "listed": True,
        "sources": {"coingecko": f"coins/markets#{case['id']}"},
        "market": {
            "price_usd": case.get("price_usd"),
            "market_cap_usd": case.get("market_cap_usd"),
            "change_24h_pct": case.get("change_24h_pct"),
        },
        "price_ath_change_pct": case.get("ath_change_pct"),
        "label": label_for(case.get("ath_change_pct")),
    }

    token: dict[str, Any] = {}
    try:
        token, tmeta = clients.gt.token("solana", mint)
        record["sources"]["token"] = tmeta.url
    except (RateLimited, HttpError) as exc:
        record["sources"]["token"] = f"failed: {type(exc).__name__}"
    record["reserve_provider_usd"] = token.get("total_reserve_in_usd")
    record["holders"] = token.get("holders")
    if token.get("price_usd"):
        record["market"].setdefault("price_usd", token.get("price_usd"))

    pools: list[dict[str, Any]] = []
    try:
        pools, pmeta = clients.gt.token_pools("solana", mint)
        record["sources"]["pools"] = pmeta.url
    except (RateLimited, HttpError) as exc:
        record["sources"]["pools"] = f"failed: {type(exc).__name__}"
    main = max(pools, key=lambda p: p.get("reserve_usd") or 0.0) if pools else {}
    age = hours_between(main["pool_created_at"], clients.clock()) if main.get("pool_created_at") else None
    txns = main.get("transactions_24h") or {}
    record["main_pool"] = {
        "address": main.get("address"),
        "reserve_usd": main.get("reserve_usd"),
        "volume_24h_usd": main.get("volume_24h_usd"),
        "age_hours": round(age, 2) if age is not None else None,
        "buys": txns.get("buys"),
        "sells": txns.get("sells"),
        "traders": txns.get("unique_traders"),
    }
    record["pool_count"] = len(pools)
    record["market"].setdefault("volume_24h_usd", case.get("volume_24h_usd"))
    if main.get("change_24h_pct") is not None:
        record["market"].setdefault("change_24h_pct", main.get("change_24h_pct"))

    authorities: dict[str, Any] = {"mint": None, "freeze": None, "read": False}
    supply = None
    try:
        info, _ = clients.sol.get_mint_info(mint)
        if info is not None:
            authorities = {"mint": bool(info.mint_authority), "freeze": bool(info.freeze_authority), "read": True}
            supply = info.supply_tokens
        record["sources"]["mint"] = "rpc:getAccountInfo"
    except (RateLimited, HttpError) as exc:
        record["sources"]["mint"] = f"failed: {type(exc).__name__}"
    record["authorities"] = authorities

    top10 = None
    if supply:
        try:
            rows, _ = clients.sol.get_largest_accounts(mint)
            amounts = [row["ui_amount"] for row in rows if row.get("ui_amount")]
            if amounts:
                top10 = round(min(100.0, sum(amounts[:10]) / supply * 100.0), 2)
            record["sources"]["holders"] = "rpc:getTokenLargestAccounts"
        except (RateLimited, HttpError) as exc:
            record["sources"]["holders"] = f"failed: {type(exc).__name__}"
    record["top10_share_pct"] = top10
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--target", type=int, default=26)
    parser.add_argument("--sleep", type=float, default=1.4)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args(argv)

    os.makedirs(CACHE, exist_ok=True)
    if args.report:
        return write_report()

    settings = Settings.from_env()
    clients = Clients(settings, SlowTransport(RequestsTransport(retries=2, backoff=6.0), args.sleep))

    if os.path.exists(SAMPLE) and not args.refresh:
        with open(SAMPLE, encoding="utf-8") as fh:
            sample = json.load(fh)
    else:
        sample = build_sample(clients.cg, args.target)
        with open(SAMPLE, "w", encoding="utf-8") as fh:
            json.dump(sample, fh, indent=1)
    print(f"{len(sample)} candidates: {sum(1 for c in sample if c['ath_change_pct'] <= -90)} collapsed, "
          f"{sum(1 for c in sample if c['ath_change_pct'] >= -35)} survived")

    batch = sample[args.offset: args.offset + args.limit]
    observed_at = now_iso()
    for index, case in enumerate(batch, 1):
        path = cache_path(case["mint"])
        print(f"[{index}/{len(batch)}] {case['symbol']}  ath={case['ath_change_pct']:.0f}%", flush=True)
        if os.path.exists(path) and not args.refresh:
            print("    cached")
            continue
        try:
            record = collect(case, clients, observed_at)
        except (RateLimited, HttpError) as exc:
            print(f"    skipped: {type(exc).__name__}")
            continue
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=1)
        print(f"    {record['symbol']} reserve={record['reserve_provider_usd']} label={record['label']}")
    return write_report()


def cache_path(mint: str) -> str:
    return os.path.join(CACHE, f"{mint}.json")


# Tokenised equities, liquid-staking and leveraged receipts, bridged assets and
# dollar tokens: they are not long-tail project tokens, and their price history
# reflects a peg or an index rather than a project's survival.
EXCLUDE_NAMES = (
    "xstock", "tokenized", "staked", "liquid staking", "leveraged", "stablecoin",
    "wrapped", "bridged", "usd", "backpack securities", "solomon",
)


def is_noise(record: dict[str, Any]) -> bool:
    blob = f"{record.get('name') or ''} {record.get('symbol') or ''}".lower()
    return any(pattern in blob for pattern in EXCLUDE_NAMES)


def all_records() -> list[dict[str, Any]]:
    records = []
    if not os.path.isdir(CACHE):
        return records
    for name in sorted(os.listdir(CACHE)):
        if name.endswith(".json") and name != "sample.json":
            with open(os.path.join(CACHE, name), encoding="utf-8") as fh:
                record = json.load(fh)
            if not is_noise(record):
                records.append(record)
    return records


def write_report() -> int:
    records = all_records()
    result = evaluate(records)
    payload = {
        "collected_at": now_iso(),
        "label_rule": {
            "collapsed": "current price <= -90% from all-time high (Coingecko markets)",
            "survived": "current price >= -35% from all-time high",
            "ambiguous": "in between; excluded from precision/recall",
            "unlabelled": "no Coingecko all-time high for this mint",
        },
        "sample_rule": "coins whose only platform is Solana, stablecoins and receipt tokens removed, most and least drawn-down halves",
        "cases": records,
    }
    os.makedirs(os.path.dirname(CASES), exist_ok=True)
    with open(CASES, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1)
    with open(REPORT, "w", encoding="utf-8") as fh:
        fh.write(render_report(result))
    print(f"{len(records)} cases ({len(result.labelled)} labelled) -> {os.path.relpath(REPORT, REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
