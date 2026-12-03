# Sentinel — grounded due diligence for long-tail Solana tokens

An autonomous, read-only agent that answers one question about any Solana mint:
**"what do I actually know about this token, and where does each number come from?"**

Built for **Long Tail: AI Agents with Coingecko Data** (Coingecko × Superteam, December 2026).
Every figure in its output carries the request that produced it, and the test suite fails if a
number ever appears without one.

![The read-only demo page](docs/assets/ui-home.png)

```
$ python3 -m sentinel scan --mint DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263

**Verdict: grade A** - no material risk flags, though 2 data gaps remain. Risk score 0/100 [E29].

| Price (USD) | $0.00000213 [E5] |
| 24h volume (all venues) | $18.94M [E8] |
| 24h volume, listed DEX pools | $1.23M [E19] |
| Total reserve (token endpoint) | $1.41M [E13] |
| Reserve, deepest pool | $215.46K [E17] |
| Mint authority | revoked [E24] |
| Top-10 token accounts | unavailable (RateLimited) [E28] |
```

---

## Quick start (three commands, no key, no network)

```bash
python3 -m sentinel demo     # replays the recorded scenario -> demo_output/
python3 -m sentinel serve    # read-only web demo on http://127.0.0.1:8765/
python3 -m unittest discover -s tests -t .   # 129 tests, offline
```

Python 3.10+. `requests` is used when present and `urllib` otherwise; nothing else is required.

| Command | What it produces |
|---|---|
| `scan --mint <addr>` | one due-diligence memo for one mint (markdown, or `--json` for the whole ledger) |
| `brief --mint A --mint B` | the same scans ranked worst-first, as a daily brief |
| `scout --limit 5` | pulls the newest Solana pools and scans their base tokens — the agent picks its own targets |
| `serve` | the single-page read-only demo (form → memo → evidence table → run log); offline it answers the two recorded mints and says so, with links, for anything else |
| `doctor` | effective configuration and provider reachability, without crashing on a healthy node |
| `demo` | replays the bundled scenario, including a 401 and a 429; the only line that changes between runs is `Scanned`, which is when you ran it (`live_output/bonk-live.md`, in contrast, is replay-pinned to its capture and a test keeps it that way) |
| `backtest --cases …` | per-rule precision/recall over the recorded case file |

## What the demo page shows

| | |
|---|---|
| ![A graded memo](docs/assets/ui-report-bonk.png) | ![Flags and data gaps](docs/assets/ui-gaps.png) |
| The verdict is generated from the findings, never written by hand. | Every missing value is named with its reason and its evidence entry. |

![The evidence ledger](docs/assets/ui-ledger.png)

## The problem

Coingecko covers 21,000+ coins and 51M+ onchain tokens. The long tail — the token that launched
forty minutes ago — is exactly where a human has to stitch four sources together by hand: a price
series, a pool reserve, the mint account, and the holder list. LLM agents are usually worse than
useless here, because the failure mode is fluent numbers nobody can trace.

Sentinel inverts that: **the agent cannot print a number it did not fetch**, and when a source
refuses or throttles, it records the gap in plain language instead of filling it in.

## How Coingecko API is used

Coingecko is the product, not decoration: the price series, the market context, the pool
liquidity, the trading flow and the very question of whether the token is indexed at all come
from it.

| Endpoint | Fields taken | Why |
|---|---|---|
| `/coins/{platform}/contract/{address}` | coin id, name, symbol **and market data** | resolves a mint to a coin; a `404` is itself a finding ("not indexed"). The answer already carries `market_data`, so the market block costs no second call — one fewer chance of a 429 |
| `/coins/{id}` | price, market cap, FDV, 24h volume, 24h/7d change, ATH drawdown, `last_updated` | used when the contract answer had no market block; Coingecko's own timestamp becomes the `as_of` |
| `/coins/{id}/market_chart` | 7 daily closes | recomputes the 7d change when the summary field is absent, so the memo never has a hole where a number should be |
| `/onchain/networks/{network}/tokens/{address}` | total reserve, holder count, price | onchain liquidity across all pools (`network=solana`) |
| `/onchain/networks/{network}/tokens/{address}/pools` | reserve, creation time, 24h buys/sells/unique traders, **the pool's own 24h volume** | picks the deepest pool, measures pool age and flow, and makes the churn check a real turnover |
| `/coins/markets`, `/coins/list`, `category=solana-ecosystem` | market summary, platform addresses | used by `scripts/build_backtest.py` to build the backtest sample (see below) |

If a run has no key, the `/onchain/*` calls come back `401` with
`"Requests without API key are not allowed for this endpoint"`. Sentinel records that as a
degradation and asks GeckoTerminal (the public data source behind those same endpoints) for the
pool facts — labelled as such in the evidence ledger, so the memo never implies Coingecko
supplied something it did not.

## How Solana is used

The facts that decide most long-tail outcomes cannot be read from a price API at all: **does the
mint still have an authority**, and **how concentrated is the supply**. Both are read directly
from the chain over JSON-RPC — read-only, no wallet, no key, no transaction:

| RPC method | What Sentinel does with it |
|---|---|
| `getAccountInfo` (`jsonParsed`) | mint authority, freeze authority, decimals, supply — the hard cap check |
| `getTokenSupply` | cross-checks the mint account; a >0.5% drift is reported as a degradation |
| `getTokenLargestAccounts` | sums the top 10 token accounts against supply → concentration |
| `getHealth` | `doctor` reachability; the answer is the string `"ok"`, which the client now handles (it used to crash) |

The public endpoint throttles that last method per-method (`429 Too many requests for a specific
RPC call`), which is a normal state, not an edge case: the run keeps going and the memo prints
`unavailable (RateLimited)` for concentration rather than a silent zero. That call is made **once**:
a method-level throttle does not clear by waiting out its `Retry-After`, so retrying only turns a
degraded memo into a slow one.

## Grounding: the evidence ledger

Every fact is written to an `EvidenceLedger` before it can be rendered:

```python
ledger.add("pool.reserve_usd", "Reserve, deepest pool", 215463.75, unit="usd_compact",
           source="GeckoTerminal", endpoint="/networks/solana/tokens/{address}/pools",
           as_of="2026-12-03T05:03:58Z", url="https://api.geckoterminal.com/api/v2/...")

ledger.display("pool.reserve_usd")   # -> "$215.46K [E17]"
```

The renderer has no formatting code of its own — it can only ask the ledger for a display string,
and the ledger always returns the value *with* its citation. `validate_grounding()` then re-checks
the finished text for (a) citations that point at nothing and (b) numbers with no citation on the
line. `--strict` turns a failure into **exit code 3**, so CI can refuse a memo that is not
grounded, and `scan --json` emits the full ledger (value, unit, source, endpoint, timestamp, URL,
and the reason for anything missing) so a reviewer can audit the memo line by line.

A value that is derived rather than fetched is labelled as such: the risk score cites the rule
version, and a fully diluted valuation computed as `price × supply` says `Sentinel (computed)` in
its source. Time windows (`24h`), timestamps and base58 addresses are the only figures allowed to
stand alone.
The test `test_invented_figure_is_caught` proves the guard works by feeding it a fabricated
market cap; it fails the build.

## Grading

Deterministic rules over normalised facts, no model in the loop. Each finding cites the evidence
keys behind it.

| Code | Check | Weight |
|---|---|---|
| R001 | mint authority still active | 40 |
| R002 | freeze authority still active | 25 |
| R003 | liquidity below the working floor (scales with the shortfall) | 12–30 |
| R004 | top-10 token accounts above the concentration cap | 15–25 |
| R005 | 24h drawdown beyond the policy band | 8–15 |
| R009 | not indexed by Coingecko | 12 |
| R006 | pool younger than the policy window | 10 |
| R007 | **the deepest pool's own 24h volume** far above that pool's reserve | 8 |
| R010 | sell-side heavy flow | 6 |
| R011 | too few unique traders | 5 |
| R012 | mint authority unreadable | 15 |
| R013 | no price and no reserve at all | 20 |
| R008 / R014 / R015 | concentration unknown / holder count unavailable / reserve totals disagree | 0 (named data gaps) |

The score sets the band — `A < 15 ≤ B < 35 ≤ C < 55 ≤ D < 75 ≤ F` — and the letter cannot promise
more than the findings support:

- a **medium** flag caps the grade at **B**, a **high** one at **C**, a **critical** one at **D**
  (so "grade A — no material risk flags" can never sit above a list of flags);
- a run that learned **nothing** (no price, no reserve, no readable mint) is **`N/A`**, not a
  middling `C`;
- the verdict line at the top of the memo is **generated from the findings** (`Assessment.summary()`),
  and a test asserts it names every flag it prints.

Two reconciliation rules exist because the sources disagree with each other:

- **Churn (R007)** compares a pool's 24h volume with *that pool's* reserve. The older version
  divided Coingecko's all-venue volume (CEX included) by one DEX pool's reserve, which flagged any
  token with a large CEX book — BONK came out at 13.4x and now reads 3.1x with no flag.
- **Reserve totals** (R015): a "total across pools" smaller than its own deepest pool is impossible.
  The pool figure wins and the disagreement is listed as a data gap instead of being averaged away.

Thresholds are configuration (`sentinel/config.py`, overridable via `SENTINEL_*` env vars), so a
judge can tighten them without touching code.

## Run log

Every step is recorded with a status, and `--json` exposes it. A real run of
`scan --mint DezX…B263` on 2026-12-03 (no key, public RPC):

```
ok        resolve.coingecko   resolved to coin id 'bonk'
ok        market.coingecko    market fields taken from the contract lookup
degraded  onchain.coingecko   API key/plan refused the onchain endpoint
degraded  onchain.fallback    pool facts taken from GeckoTerminal public API
degraded  pools               20 pool(s); using the deepest by reserve
ok        solana.mint         mint and freeze authority read at slot 476845251
ok        solana.supply       getTokenSupply agrees with the mint account
degraded  solana.holders      largest-account read failed: RateLimited
```

Four of eight steps degraded and the memo still printed — that is the property the track asks
about ("does it act reliably on its own?"). The committed copy of that run is
`live_output/bonk-live.md`: `python3 scripts/regenerate_live_output.py` reproduces it byte for byte
from the recording (the clock is pinned to the capture's `recorded_at`), and `tests/test_artifacts.py`
fails if the two ever drift apart.

## Backtest

`backtest/cases.json` holds 24 mints sampled from Coingecko's Solana-only coins (most and least
drawn-down halves), each measured against the live providers. `python3 -m sentinel backtest`
re-scores them with the same rules and prints the report in `backtest/report.md`:

| Rule | Fired | Precision | Recall |
|---|---|---|---|
| R001 mint authority active | 5 | 80% | 21% |
| R003 thin liquidity | 2 | 50% | 5% |
| R010 sell-side flow | 3 | 100% | 16% |
| **any flag** | 10 | **70%** | **37%** |
| grade D/F | 6 | 67% | 21% |

Read it as it is written: the label is **drawdown from the all-time high**, which is *not* the same
thing as a rug, and most of the misses are ordinary liquid tokens that simply lost value. The
policy is diagnostic, not prognostic — and it says so in every memo. The useful false alarms are
the other direction: tokens still near their high with a live mint or freeze authority.

## Tests

```bash
$ python3 -m unittest discover -s tests -t .
Ran 129 tests in 0.75s
OK
```

Everything runs offline against recorded or hand-built payloads:

| File | What it pins down |
|---|---|
| `test_transport.py` | retry/backoff, `Retry-After`, 429 vs 5xx, the per-call retry policy (an RPC 429 is attempted once), URL normalisation, JSON-RPC replay keyed on method+params, fixture-miss diagnostics, recorder round-trip |
| `test_coingecko.py` | contract resolution incl. `404` → unlisted, `401` → `PlanNotAllowed`, throttle handling, absent-field tolerance, chart parsing, onchain pool flattening |
| `test_solana.py` | `jsonParsed` mint info, null vs live authorities, non-mint accounts, 429 → `RateLimited`, **`getHealth` answering `"ok"`** |
| `test_evidence.py` | formatting for every unit, ledger identity rules, orphan citations, fabricated-number detection |
| `test_risk.py` | every rule at its boundary, grade bands, **grade caps**, **`N/A` instead of `C`**, churn on pool turnover |
| `test_agent.py` | end-to-end on the recorded scenario: indexed vs unlisted, degradation visible, "all providers fail" still guarded, chart fallback, **reserve reconciliation**, **holder-count gap**, **computed FDV**, **verdict matches flags** |
| `test_cli.py` | scan/brief/demo/doctor exit codes and artefacts, **`--strict` → exit 3**, doctor on a healthy node |
| `test_web.py` | the served page: memo, ledger, JSON, security headers, bad mint → 400, live scans refused without `--allow-live` |
| `test_backtest.py` | label thresholds, fact reconstruction, precision/recall arithmetic, report rendering |
| `test_artifacts.py` | the committed `live_output` memo still equals a fresh replay of its recording; two replays of the same scenario with the same clock are byte-identical |

## Architecture

```mermaid
flowchart LR
    S["Coingecko REST + onchain API<br/>GeckoTerminal (fallback)<br/>Solana JSON-RPC"] --> T["Transport<br/>retry · replay · record"]
    T --> A["Agent<br/>8 fixed steps"]
    A --> L["Evidence ledger<br/>value · source · endpoint · as_of"]
    L --> R["Rules R001-R015"]
    R --> M["Memo / JSON / web page / brief"]
    L --> M
```

![Architecture](docs/assets/architecture.png)

The full diagram, the degradation ladder and the two invariants are in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). The 3-minute video script is
[`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md).

## Threat model and boundaries

- **Read-only.** No wallet, no key, no signature, no transaction — `scan` cannot move a token.
  The web demo only answers `GET`, stores nothing, and refuses live scans unless started with
  `--allow-live`.
- **The offline demo says what it cannot do.** With `--allow-live` off it replays two recorded
  mints; the landing page names them, and any other mint gets a page that says it is not in the
  recording and offers the two examples plus the two ways to scan for real. No dead-end 404.
- **The API key never leaves the process.** It is read from the environment, never written to a
  memo, a JSON file or a page; `doctor` prints `"set"` / `"not set"` and nothing else.
- **The data can lie.** A token can call itself `USDC`, wash-trade its own pool, or list a pool it
  does not control. Sentinel mitigates what it can mechanically: the churn rule uses one pool's own
  volume, supply is cross-checked between two RPC methods, a reserve total below its own pool is
  refused, and an RPC that returns nonsense produces a data gap rather than a confident number.
  It does not detect honeypots, contract-source fraud or social engineering — see Roadmap.
- **Rate limits are a cost, not a bug.** The public plan and public RPC throttle; the memo says so
  and the demo runs offline from recorded answers. A production deployment would hold keys and a
  dedicated RPC, which is why the clients already negotiate plan-specific headers.
- **Privacy.** The CLI writes memos to disk; the web demo stores nothing and logs only method and
  path to stderr. No accounts, no cookies, no analytics.

## Limitations, stated plainly

- **Rule-based, not predictive.** The grade counts policy checks that fired. It does not forecast
  price, and the backtest above shows exactly how far it does and does not travel that way.
- **Holder concentration is per token account**, not per owner; one wallet with many accounts looks
  like many holders. The memo labels it "Top-10 token accounts" for that reason.
- **The public RPC throttles.** Concentration is therefore often `unavailable` in keyless runs;
  point `SOLANA_RPC_URL` at a dedicated node to close the gap.
- **Scam detection is out of scope.** No socials, no contract-source audit, no honeypot simulation —
  those are the next three tools, and the ledger is the seam they plug into. See
  [`docs/ROADMAP.md`](docs/ROADMAP.md) for the 30/90-day plan.

## Numbers

- Four sources, four browser tabs and a spreadsheet → **one command, about a second**, and the
  same answer twice. Measured on 2026-12-03 (public plan, public RPC, BONK): **0.75 s and 0.94 s**
  for two consecutive live scans.
- A memo is **~1.2 KB of markdown** plus a JSON audit trail; the whole pipeline is **~3,600 lines
  of Python**, standard library only.
- **129 tests, no network**, 0.75 s: the suite is fast enough to run before every commit.
- A live scan costs **7 HTTP calls** when the key-gated endpoints are unavailable — the contract
  lookup, `/onchain/tokens` (401), GeckoTerminal token and pools, then `getAccountInfo`,
  `getTokenSupply` and `getTokenLargestAccounts`. (v2 said "4–6"; measured, it was 7 then too.)
  With an Analyst key it is **6–8**: the onchain endpoints replace the two GeckoTerminal calls, and
  `/coins/{id}` plus a chart call are added only when the contract answer has no market block.
- **Where the seconds go is throttling, not the pipeline.** Coingecko's public plan answers a 429
  with `Retry-After`; Sentinel honours it (bounded at 60 s), so a scan taken during a throttle can
  take a minute — **63.9 s** measured — and still produces the same memo. The public RPC's 429 is
  different: it is per method, it does not clear by waiting, and v2 retried it four times, adding
  **~30 s** to every scan (30.8 s in the independent review, 31.1 s reproduced here) before printing
  `unavailable (RateLimited)` anyway. Now that call is made once: **31.1 s → 0.9 s** on the same
  machine, same conditions, byte-identical memo (`unavailable (RateLimited)` gap included).

## Layout

```
sentinel/
  transport.py   one Transport interface: live (retrying), fixture replay, recorder
  evidence.py    EvidenceLedger, unit formatting, grounding validator
  risk.py        Facts -> Findings -> grade (pure functions), reserve/turnover reconciliation
  agent.py       the fixed pipeline, step log, degradation ladder
  memo.py        markdown rendering, citations only via the ledger
  html.py        the same report as a page
  web.py         the read-only demo server
  backtest.py    cases -> per-rule precision/recall
  cli.py         scan / brief / scout / serve / doctor / demo / backtest
  sources/       coingecko.py, geckoterminal.py, solana.py
fixtures/        recorded scenarios (demo + one live capture) and their notes
backtest/        cases.json and report.md, plus the collection cache
scripts/         build_backtest.py, render_screens.py, render_architecture.py, record_fixtures.py,
                 regenerate_live_output.py (replays the live capture into live_output/)
tests/           129 tests, no network
docs/            ARCHITECTURE, DEMO_SCRIPT, ROADMAP, assets/ (real renders, not text on black)
```

## Configuration

Copy `.env.example` to `.env` (or export the variables). Nothing secret is ever committed;
`.env` is git-ignored and the memo/JSON never echo the key.

## Data attribution

Price, market and onchain data provided by [CoinGecko](https://www.coingecko.com) under its
[attribution guide](https://brand.coingecko.com/resources/attribution-guide). Onchain pool data
from the Coingecko onchain API, or from the GeckoTerminal public API when that endpoint is
unavailable. Solana account data from a public RPC node. Not investment advice.

## License

MIT — see [`LICENSE`](LICENSE).
