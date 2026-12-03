"""Record a replayable scenario from the live providers.

    python scripts/record_fixtures.py --out fixtures/demo-long-tail.json

The output file is exactly what ``--fixtures`` reads: every request/response the
agent made, in order, including error answers (a 401 from a plan-gated endpoint
or a 429 from a throttled RPC method is part of the story and must replay too).

Only read-only calls are made.  No key is required; if ``COINGECKO_API_KEY`` is
set it is sent to Coingecko and never written to the file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sentinel.config import Settings  # noqa: E402
from sentinel.sources.coingecko import CoingeckoClient  # noqa: E402
from sentinel.sources.geckoterminal import GeckoTerminalClient  # noqa: E402
from sentinel.sources.solana import SolanaRpcClient  # noqa: E402
from sentinel.transport import RequestsTransport  # noqa: E402

DEFAULT_MINTS = {
    # A large, Coingecko-indexed token: the "clean" path.
    "bonk": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    # A pool minted minutes before the capture: the long-tail path.
    "pqc": "GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump",
}

CG_PAUSE = 14.0   # the public Coingecko API throttles well below one call a second
CG_PAUSE = 20.0   # the public Coingecko API throttles well below one call a second
RPC_PAUSE = 2.0
GT_PAUSE = 3.0

# Top-level keys the client never reads; dropping them keeps the scenario small.
DROP_COIN_KEYS = (
    "tickers",
    "status_updates",
    "community_data",
    "developer_data",
    "public_interest_stats",
    "localization",
)
MAX_POOLS = 8


class Recorder:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.transport = RequestsTransport(retries=2, backoff=3.0)
        self.responses: list[dict] = []

    def call(self, method: str, url: str, headers: dict, body: dict | None, pause: float, attempts: int = 1) -> dict:
        entry = {"method": method, "url": url, "status": 0, "body": None}
        for attempt in range(attempts):
            try:
                resp = self.transport.request(method, url, headers, body)
                payload = _decode(resp.text)
                status = resp.status
            except Exception as exc:  # noqa: BLE001 - an error answer is still worth recording
                payload = {"error": type(exc).__name__, "message": str(exc)}
                status = getattr(exc, "status", 599)
            entry = {"method": method, "url": url, "status": status, "body": _prune(url, payload)}
            if body is not None:
                entry["request"] = body
            marker = "ok " if status < 400 else "ERR"
            print(f"  [{marker}] {status} {method} {url[:110]}")
            if status != 429 or attempt == attempts - 1:
                break
            print(f"         throttled, waiting 35s before retry {attempt + 1}")
            time.sleep(35.0)
        self.responses.append(entry)
        time.sleep(pause)
        return entry

    def save(self, path: str, mints: list[str]) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        payload = {
            "name": os.path.splitext(os.path.basename(path))[0],
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "mints": mints,
            "responses": self.responses,
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        print(f"wrote {path} ({len(self.responses)} exchanges, {os.path.getsize(path) // 1024} KiB)")


def _decode(text: str):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text[:4000]


def _prune(url: str, payload):
    """Remove fields the client never reads, and cap the pool list."""
    if not isinstance(payload, dict):
        return payload
    if "/coins/" in url and "/market_chart" not in url and "contract" not in url:
        payload = {k: v for k, v in payload.items() if k not in DROP_COIN_KEYS}
    if "/pools" in url and isinstance(payload.get("data"), list):
        payload = {**payload, "data": payload["data"][:MAX_POOLS]}
    return payload


def record(mints: dict[str, str], out: str) -> None:
    settings = Settings.from_env()
    recorder = Recorder(settings)
    cg = CoingeckoClient(recorder.transport, settings)
    gt = GeckoTerminalClient(recorder.transport, settings)
    sol = SolanaRpcClient(recorder.transport, settings)

    for label, mint in mints.items():
        print(f"- {label} {mint}")
        recorder.call("GET", cg._url(f"/coins/solana/contract/{mint}"), settings.coingecko_auth_headers(), None, CG_PAUSE, attempts=3)
        recorder.call("GET", cg._url(f"/onchain/networks/solana/tokens/{mint}"), settings.coingecko_auth_headers(), None, 2.0)
        recorder.call("GET", f"{settings.geckoterminal_base_url}/networks/solana/tokens/{mint}", {}, None, GT_PAUSE)
        recorder.call("GET", f"{settings.geckoterminal_base_url}/networks/solana/tokens/{mint}/pools?page=1", {}, None, GT_PAUSE)
        recorder.call(
            "POST",
            settings.solana_rpc_url,
            {"Content-Type": "application/json"},
            {"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo", "params": [mint, {"encoding": "jsonParsed"}]},
            RPC_PAUSE,
        )
        recorder.call(
            "POST",
            settings.solana_rpc_url,
            {"Content-Type": "application/json"},
            {"jsonrpc": "2.0", "id": 2, "method": "getTokenSupply", "params": [mint]},
            RPC_PAUSE,
        )
        recorder.call(
            "POST",
            settings.solana_rpc_url,
            {"Content-Type": "application/json"},
            {"jsonrpc": "2.0", "id": 3, "method": "getTokenLargestAccounts", "params": [mint]},
            RPC_PAUSE,
        )
        # The market data fetch, only meaningful for an indexed coin.
        if label == "bonk":
            recorder.call(
                "GET",
                cg._url("/coins/bonk", {"localization": "false", "tickers": "false", "market_data": "true", "community_data": "false", "developer_data": "false", "sparkline": "false"}),
                settings.coingecko_auth_headers(),
                None,
                CG_PAUSE,
            )
            recorder.call(
                "GET",
                cg._url("/coins/bonk/market_chart", {"vs_currency": "usd", "days": "7", "interval": "daily"}),
                settings.coingecko_auth_headers(),
                None,
                CG_PAUSE,
            )

    recorder.save(out, list(mints.values()))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join("fixtures", "demo-long-tail.json"))
    parser.add_argument("--bonk", default=DEFAULT_MINTS["bonk"])
    parser.add_argument("--long-tail", default=DEFAULT_MINTS["pqc"], help="mint of the small/new token")
    args = parser.parse_args()
    record({"bonk": args.bonk, "pqc": args.long_tail}, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
