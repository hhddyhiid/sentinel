# Roadmap

What is deliberately not in this build, and in what order it would be added. Nothing here is
claimed as done.

## Next 30 days

1. **Watchlist with scheduled scans.** `sentinel watch --file mints.txt --interval 24h` writing one
   brief per day and posting it to a Telegram or Discord webhook. The pipeline already produces the
   artifact; this is a loop and a delivery target. Shadow mode only — no positions, no keys.
2. **Holder concentration per owner.** `getTokenLargestAccounts` returns token accounts, so one
   wallet with many accounts looks like many holders. Aggregate by owner with
   `getTokenAccountsByOwner` or a DAS provider, and keep the current per-account figure as the
   fallback when the RPC refuses the fan-out.
3. **Analyst-plan path.** A Coingecko Analyst key unlocks `/onchain/*` (total reserve, holders,
   pool history) and the megafilter endpoint, which is a much better target selector than
   "newest pools". The client already negotiates the plan; only the key and a recorded comparison
   are missing.

## Next 90 days

4. **Optional LLM summary — after the ledger, never inside it.** A model may turn
   `ledger.display(key)` strings into a paragraph, and the grounding check rejects any figure that
   is not one of those strings. This is the honest way to be an "AI agent" without giving up
   traceability, and it is a separate module with its own tests.
5. **Rule calibration from the backtest.** `backtest/cases.json` is the seed: once it covers
   100+ labelled mints, the thresholds in `config.py` can be fitted rather than hand-picked, and
   the report can quote precision/recall per rule.
6. **Squads / treasury template.** A read-only pre-flight for a treasury proposal: scan the token
   being accepted, attach the memo and its JSON to the proposal, refuse to continue if the grade is
   N/A or F. Still no signing from this codebase.
7. **Source diversity.** Add one independent price series (Jupiter quote or Birdeye) so a single
   provider outage degrades rather than removes the market block, and cross-check the two prices
   the way supply is already cross-checked.
