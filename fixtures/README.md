# Recorded scenario

`demo-long-tail.json` is a real recording made by `scripts/record_fixtures.py` on
**2026-12-03, 05:00:36 UTC** (the file's own `recorded_at`), against:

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

A second, unedited capture made with `scan --record` on **2026-12-03 06:23:15 UTC** (the file's own
`recorded_at`) — the run that produced `live_output/bonk-live.md`. Unlike the demo scenario it is
**not** cleaned up, and what it shows is one key-gated endpoint plus one throttled RPC method:

| Exchange | Status | What the memo does with it |
|---|---|---|
| `GET /coins/solana/contract/{bonk}` | **200**, and it carries `market_data` | the market block is filled from the contract lookup, so `/coins/{id}` is never requested |
| `GET /onchain/networks/solana/tokens/{bonk}` | **401** | GeckoTerminal supplies the pool facts, labelled as such in the ledger |
| `GET /networks/solana/tokens/{bonk}/pools` | 200 | 20 pools; the deepest one is used |
| `POST getAccountInfo`, `POST getTokenSupply` | 200 | mint/freeze authority and the supply cross-check |
| `POST getTokenLargestAccounts` | **429** | `Top-10 token accounts: unavailable (RateLimited)`, listed as data gap R008 |

The 429 is a recorded answer, not an error the replay retries; the live transport does not retry an
RPC 429 either (a per-method throttle does not clear by waiting), so replay and live run take the
same path. It exists to demonstrate that a degraded live run still produces a grounded memo:

```bash
python3 -m sentinel scan --mint DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 \
    --fixtures fixtures/live-bonk.json --out /tmp/bonk-live.md --quiet
```

Note that the contract lookup now carries `market_data`, so the demo scenario's `/coins/bonk`
response is no longer requested when a run resolves the coin; the recording keeps it because it
was real, and the tests use it to cover the fallback path.

The committed memo is generated from this recording with the clock pinned to `recorded_at`:

```bash
python3 scripts/regenerate_live_output.py           # rewrite live_output/bonk-live.md
python3 scripts/regenerate_live_output.py --check   # exit 1 if the committed copy is stale
```

`tests/test_artifacts.py` runs the same replay and fails if the two ever disagree again.
