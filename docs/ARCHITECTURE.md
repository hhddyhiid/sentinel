# Architecture

The whole system is one fixed pipeline. Nothing in it generates text: steps produce
numbers, rules turn numbers into findings, and the renderer can only print what the
evidence ledger already holds.

```mermaid
flowchart TD
    CLI["CLI: scan / brief / scout / serve / demo / doctor"]
    WEB["Read-only web demo<br/>python3 -m sentinel serve"]
    AGENT["DueDiligenceAgent<br/>fixed 8-step pipeline"]

    subgraph SRC["Sources (read-only, no keys required)"]
        CG["Coingecko REST v3<br/>/coins/{platform}/contract/{address}<br/>/coins/{id}<br/>/coins/{id}/market_chart"]
        CGON["Coingecko onchain API<br/>/onchain/networks/{network}/tokens/{address}<br/>.../tokens/{address}/pools"]
        GT["GeckoTerminal public API<br/>tokens + pools (fallback)"]
        RPC["Solana JSON-RPC<br/>getAccountInfo · getTokenSupply<br/>getTokenLargestAccounts"]
    end

    subgraph TR["Transport"]
        LIVE["RequestsTransport<br/>retry + Retry-After<br/>429 vs 5xx"]
        FIX["FixtureTransport<br/>replay recorded answers"]
        REC["RecordingTransport<br/>write a scenario as it runs"]
    end

    subgraph CORE["Agent core"]
        LEDGER["EvidenceLedger<br/>value + unit + source + endpoint + as_of + url"]
        FACTS["Facts<br/>normalised numbers only"]
        RISK["risk.py<br/>R001-R015 rules"]
        MEMO["memo.py<br/>renderer: ledger.display() only"]
        HTML["html.py<br/>same report, as a page"]
    end

    CLI --> AGENT
    WEB --> AGENT
    AGENT --> LIVE
    AGENT --> FIX
    AGENT --> REC
    LIVE --> CG
    LIVE --> CGON
    LIVE --> GT
    LIVE --> RPC
    FIX -.replays.-> CG
    FIX -.replays.-> GT
    FIX -.replays.-> RPC
    CG --> LEDGER
    CGON --> LEDGER
    GT --> LEDGER
    RPC --> LEDGER
    LEDGER --> FACTS
    FACTS --> RISK
    RISK --> LEDGER
    LEDGER --> MEMO
    LEDGER --> HTML

    CGON -- "401 / plan not allowed" --> GT
    GT -- "429 / unavailable" --> GAP["named data gap<br/>(never a zero)"]
    RPC -- "429 on getTokenLargestAccounts" --> GAP
    GAP --> RISK
```

## The degradation ladder

| Failure | What happens | What the memo shows |
|---|---|---|
| Coingecko onchain endpoint returns 401/403 | the pool facts are fetched from the GeckoTerminal public API, labelled as such | `degraded  onchain.fallback` in the run log; every affected row cites GeckoTerminal |
| `/coins/{id}` is throttled (429) | the market block is marked missing; price and 24h change fall back to the pool snapshot | `unavailable (RateLimited)` with the reason, not `$0` |
| `getTokenLargestAccounts` is throttled or refused | concentration is not scored; the call is made once, because a per-method throttle does not clear by waiting out `Retry-After` | data gap `R008`, top-10 row says `unavailable (RateLimited)` |
| the mint account cannot be read | authority is unknown, not "revoked" | data gap `R012`; grade capped at C |
| nothing at all can be read | no rating is issued | `Verdict: not rated (N/A)` |

## The two invariants the tests enforce

1. **No number without a citation.** `memo.render_memo()` can only obtain a value through
   `ledger.display(key)`, which appends `[En]`. `validate_grounding()` re-checks the finished
   text for orphan citations and for figures on a line with no citation; `--strict` turns that
   into exit code 3 so CI can gate on it.
2. **No verdict that outruns the flags.** `Assessment.summary()` builds the first line from the
   findings; a medium flag caps the grade at B, a high one at C, a critical one at D, and a run
   that learned nothing is `N/A` rather than a middling `C`.

## Why the rules are deterministic

The track asks whether an agent *acts reliably on its own and grounds its answers in data*. A
language model in the scoring path would make that untestable — and a hallucinated market cap
is exactly the failure mode this project is about. So the pipeline is deterministic, and the
seam for an LLM is deliberately after the ledger: any summariser may read `ledger.display(key)`
and must not compute a figure of its own. The optional summary layer in `docs/ROADMAP.md`
follows that rule.
