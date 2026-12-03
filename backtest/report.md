# Backtest — does the grade separate collapsed tokens from survivors?

24 mints scanned with the live providers between 2026-12-03T06:05:16Z and 2026-12-03T06:18:16Z; 24 carry a label (19 collapsed, 5 survived).

## Label

- **collapsed**: current price at least 90% below the token's all-time high, as reported by Coingecko.
- **survived**: current price within 35% of the all-time high.
- everything else (including tokens Coingecko does not index) is left unlabelled and out of the precision/recall columns.

The label comes from price history only; the rules read liquidity, authorities, flow and concentration. Drawdown is not the same thing as a rug — a token can fall 95% over two years with no fraud at all — so read the numbers as *separation*, not as detection accuracy.

## Per-rule precision and recall (label = collapsed)

| Rule | Check | Fired | Precision | Recall |
|---|---|---|---|---|
| R001 | Mint authority still active | 5 | 80% | 21% |
| R002 | Freeze authority still active | 2 | 0% | 0% |
| R003 | Thin liquidity | 2 | 50% | 5% |
| R010 | Sell-side heavy flow | 3 | 100% | 16% |
| R011 | Few unique traders | 3 | 33% | 5% |
| ANY | any actionable flag | 10 | 70% | 37% |
| D/F | grade D or F | 6 | 67% | 21% |

## What this says

- When the policy flagged a token, 70% of those tokens are in fact far below their peak, and it flagged 37% of the far-below-peak tokens.
- Most of the misses are ordinary, liquid tokens that simply lost value while their mint authority stayed revoked and their pool stayed deep. That is the difference between a *flag* and a *forecast*: this policy says what can go wrong structurally, not where the price is going.
- The false alarms are the useful ones: a token near its high with a live mint authority (OTFY) is exactly the case a holder needs to see before the supply is diluted.

## Grade distribution

| Grade | Collapsed | Survived |
|---|---|---|
| A | 15 | 2 |
| B | 0 | 1 |
| D | 4 | 2 |

## Collapsed but not flagged

| Token | ATH drawdown | Grade | Score | Why it slipped through |
|---|---|---|---|---|
| TRUMP | -99.0% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| SLERF | -99.0% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable; Reserve totals disagree |
| FWOG | -99.6% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| AIX | -99.6% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable; Reserve totals disagree |
| GOAT | -99.2% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| DRIFT | -99.6% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| FIDA | -99.9% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable; Reserve totals disagree |
| ACT | -99.3% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable; Reserve totals disagree |
| ME | -99.8% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| SHDW | -99.3% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| WEN | -99.2% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable |
| MOBILE | -99.6% | A | 0 | no rule fired; Holder concentration unknown; Holder count unavailable; Reserve totals disagree |

## Flagged but still near its high

| Token | ATH drawdown | Grade | Flags |
|---|---|---|---|
| OZA | -6.3% | B | R003, R011 |
| OTFY | -0.0% | D | R001, R002, R011 |
| $INF8 | -11.2% | D | R002 |

## Reproduce

```bash
python3 -m sentinel backtest --cases backtest/cases.json
python3 scripts/build_backtest.py --refresh   # re-collect from the live providers
```
