# Demo video script — 2:50, one take, no editing tricks

Submission limit is 3:00. Everything below is reproducible on a clean machine with Python 3.10+
and no API key: `python3 -m sentinel demo` and `python3 -m sentinel serve` replay the recorded
scenario; the live segments only need outbound HTTPS.

Recording setup: 1920×1080, terminal at 16–18 pt, browser zoom 110 %, no bookmarks bar, no
notifications. Mouse is enlarged and moves slowly. Cut nothing out except waiting time — if a
provider throttles, keep it in the video, it is part of the argument.

---

## 0:00 – 0:15 · Hook

| On screen | Voice-over |
|---|---|
| Terminal, empty. Typing starts. | "Someone asks an AI agent: is this token safe? It answers in a confident paragraph, with a market cap, a liquidity figure and a risk grade. Where did those numbers come from?" |
| Paste a mint, hit `enter` — nothing else yet | "This is a Solana token that launched forty minutes ago. Four different sources know something about it. Any of them can be wrong, stale, or throttled." |

## 0:15 – 0:30 · The claim

| On screen | Voice-over |
|---|---|
| `python3 -m sentinel serve` → open `http://127.0.0.1:8765/` | "Sentinel is a due-diligence agent whose one rule is architectural: it cannot print a number it did not fetch. Run one command, no key, no network." |
| Hover the landing page, click **BONK** | "Every scan starts from a mint address, and every page is a view over the same evidence ledger the CLI writes." |

## 0:30 – 1:05 · The memo

| On screen | Voice-over |
|---|---|
| Scroll slowly through the verdict card, then Market snapshot | "The verdict is generated from the findings — it is not a sentence someone wrote. Grade A, no material risk flags, risk score 0 out of 100." |
| Point at `$1.40M [E13]`, then `$210.53K [E17]` | "Total reserve across pools is 1.40 million. The deepest pool holds 210 thousand. The churn check compares a pool's own 24-hour volume with that pool's reserve — 3.1 times, which is normal. An earlier version compared the all-venue volume, including CEX flow, with one pool and called this a wash-trading pattern. That was wrong, and the ledger shows why." |
| Point at `Total reserve` and `Reserve, deepest pool` on PQC later | "And when a provider's total comes back smaller than one of its own pools, the run does not average it away — it uses the pool figure and files the disagreement as a data gap." |

## 1:05 – 1:30 · The ledger

| On screen | Voice-over |
|---|---|
| Click **JSON with the full ledger** | "Every row on the page is an entry here: the value, the unit, the source, the endpoint, the timestamp and the URL. This is the audit trail a reviewer can walk line by line." |
| Scroll to the evidence table, highlight `E28` | "When the public RPC refuses the largest-accounts call, concentration is not scored — the entry says unavailable, with the reason, and it becomes a named data gap instead of a silent zero." |
| Terminal: `python3 -m unittest tests.test_evidence -v` | "A test proves the guard works: feed the renderer a fabricated market cap and the build fails." |

## 1:30 – 1:55 · Failure is a feature

| On screen | Voice-over |
|---|---|
| Terminal: `python3 -m sentinel doctor` | "Doctor checks the providers without crashing on a healthy node. A 429 on the public plan is reported as a normal state, not a broken setup." |
| Terminal: `python3 -m sentinel scan --mint <PQC> --quiet` then open the memo | "Here the token is not indexed yet, its pool is one hour old, and liquidity is 1.69 thousand dollars. The memo still prints, with three flags — and the verdict names all three." |
| Terminal: `python3 -m sentinel scan --mint <mint with nothing> --strict; echo $?` | "If grounding fails, strict mode exits non-zero, so a CI gate can refuse the memo." |

## 1:55 – 2:20 · Acting on its own

| On screen | Voice-over |
|---|---|
| Terminal: `python3 -m sentinel scout --limit 5` | "Scout is the agent picking its own targets: the newest Solana pools, then a ranked brief worst-first. No human chooses the mints." |
| Show `demo_output/brief.md` | "This is the daily brief shape: grade, score and the worst flag per token, sorted so the risky ones come first." |
| Show the backtest table in the README (24 mints) | "Twenty-four mints, labelled by how far they sit below their all-time high, scored by the same rules: per-rule precision and recall, and the misses listed one by one. The numbers are modest and stated as such." |

## 2:20 – 2:45 · Why it matters

| On screen | Voice-over |
|---|---|
| Slide or README section "Threat model" | "The agent is read-only: no wallet, no signature, no key in the page. The data can lie — a token can fake its name and wash-trade its own pool — so every figure is attributed, and the gaps are printed next to the numbers." |
| README first screen | "For a long-tail token, the honest answer is often 'here is what I could verify, here is what I could not'. Sentinel makes that answer the product." |

## 2:45 – 2:50 · Close

| On screen | Voice-over |
|---|---|
| End card: repo URL, `python3 -m sentinel demo`, grade table | "Clone it, run one command, and check every number yourself. Sentinel — grounded due diligence for the long tail." |

---

## Command card (for the description box)

```bash
git clone <repo> && cd sentinel
python3 -m sentinel demo                  # offline, recorded scenario, 1s
python3 -m sentinel serve                 # read-only web demo on :8765
python3 -m unittest discover -s tests -t .   # 100+ tests, no network
python3 -m sentinel doctor                # provider health, no crash on "ok"
python3 -m sentinel scan --mint DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 --strict
```
