# Recorded scenario

`demo-long-tail.json` is a real recording made by `scripts/record_fixtures.py` on
**2026-12-03, 05:00 UTC**, against:

- `https://api.coingecko.com/api/v3` (public plan, no key)
- `https://api.geckoterminal.com/api/v2`
- `https://api.mainnet-beta.solana.com`

Two mints, chosen to represent the two halves of the long tail:

| Key | Mint | Why it is here |
|---|---|---|
| `bonk` | `DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263` | indexed by Coingecko: the full market-data path |
| `pqc` | `GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump` | "Post-Quantum Cat", a pool minted 12 minutes before the capture: the unlisted path |

What the recording captures on purpose:

| Exchange | Status | Why it matters |
|---|---|---|
| `GET /coins/solana/contract/{pqc}` | **404** | the "not indexed by Coingecko" finding (R009) |
| `GET /onchain/networks/solana/tokens/{mint}` | **401** | the key-gated endpoint; drives the GeckoTerminal fallback |
| `POST getTokenLargestAccounts` | **429** | the throttled RPC method; drives `unavailable (RateLimited)` |
| `GET /coins/bonk` | 200 | market data, including `last_updated` used as `as_of` |
| `POST getAccountInfo` | 200 | mint authority / freeze authority / supply |

Two edits were made to the recorded bodies, and nothing else:

1. Fields the client never reads were removed from `/coins/{id}` (`tickers`,
   `community_data`, `developer_data`, `status_updates`, `public_interest_stats`,
   `localization`) to keep the file small.
2. Pool lists were truncated to the first 8 pools.

Values themselves are untouched. `python3 -m sentinel demo` replays this file; to make a fresh
one, run `python3 scripts/record_fixtures.py --out fixtures/demo-long-tail.json` (takes ~2
minutes because the public Coingecko API throttles).

## `live-bonk.json`

A second, unedited capture made with `scan --record` on 2026-12-03 05:47 UTC — the run that
produced `live_output/bonk-live.md`. Unlike the demo scenario it is **not** cleaned up: it keeps a
`429` from `/coins/{id}` (so the market block shows `unavailable (RateLimited)` while price and
change fall back to the pool snapshot) and a `429` from `getTokenLargestAccounts`. It exists to
demonstrate that a degraded live run still produces a grounded memo:

```bash
python3 -m sentinel scan --mint DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 \
    --fixtures fixtures/live-bonk.json --out /tmp/bonk-live.md --quiet
```

Note that the contract lookup now carries `market_data`, so the demo scenario's `/coins/bonk`
response is no longer requested when a run resolves the coin; the recording keeps it because it
was real, and the tests use it to cover the fallback path.
