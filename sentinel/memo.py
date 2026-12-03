"""Markdown rendering.

The renderer never formats a number itself: it asks the ledger for
``display(key)``, which already carries the ``[En]`` citation.  That is the
mechanical reason a fabricated figure cannot appear in a memo.

The verdict is derived from the findings, never written by hand: if a flag is
listed under "Flags", the line at the top names it, so the summary and the
body cannot contradict each other.
"""

from __future__ import annotations

from .evidence import EvidenceLedger

REMEDIATION = {
    "R001": "revoke the mint authority, which turns the reported supply into a hard cap",
    "R002": "revoke the freeze authority, so holders can always sell",
    "R003": "grow the pool reserve above the configured floor",
    "R004": "see the top accounts disclosed as locked treasury or vesting wallets",
    "R005": "let the 24h change settle back inside the configured band",
    "R006": "re-scan once the pool is older than the configured window",
    "R007": "see the pool's own volume fall below the configured multiple of its reserve across several days",
    "R008": "retry when the RPC node allows the largest-accounts call",
    "R009": "see a Coingecko listing, which adds an independent price series",
    "R010": "see balanced buy and sell flow over a full day",
    "R011": "see a wider set of unique traders",
}

MARKET_ROWS = (
    ("Price (USD)", "price.usd"),
    ("24h price change", "price.change_24h"),
    ("7d price change", "price.change_7d"),
    ("Market cap", "market.cap_usd"),
    ("Fully diluted valuation", "market.fdv_usd"),
    ("24h volume (all venues)", "volume.usd_24h"),
    ("24h volume, listed DEX pools", "volume.dex_24h"),
    ("Total reserve (token endpoint)", "onchain.reserve_usd"),
    ("Reserve, deepest pool", "pool.reserve_usd"),
    ("Pools found", "pool.count"),
    ("Holder count", "holders.count"),
)

CONTRACT_ROWS = (
    ("Mint authority", "mint.authority"),
    ("Freeze authority", "mint.freeze_authority"),
    ("Supply", "supply.tokens"),
    ("Decimals", "supply.decimals"),
    ("Top-10 token accounts", "holders.top10_share"),
    ("Pool age", "pool.age_hours"),
    ("Main-pool volume (24h)", "pool.volume_24h_usd"),
    ("Buys (24h)", "txns.buys_24h"),
    ("Sells (24h)", "txns.sells_24h"),
    ("Unique traders (24h)", "txns.unique_traders_24h"),
)

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _row(label: str, ledger: EvidenceLedger, key: str) -> str:
    entry = ledger.get(key)
    if entry is None:
        return f"| {label} | not recorded in this run |"
    return f"| {label} | {entry.display()} |"


def _cites(ledger: EvidenceLedger, keys: list[str]) -> str:
    ids = []
    for key in keys:
        entry = ledger.get(key)
        if entry is not None and entry.id not in ids:
            ids.append(entry.id)
    return " ".join(f"[{i}]" for i in ids)


def verdict_line(report) -> str:
    """The first line of the memo, built from the assessment itself."""
    ledger = report.ledger
    score = ledger.display("risk.score") if ledger.get("risk.score") else "n/a"
    summary = report.assessment.summary()
    if report.grade == "N/A":
        return f"**Verdict: not rated (N/A)** - {summary}. Data-gap penalties total {score}."
    return f"**Verdict: grade {report.grade}** - {summary}. Risk score {score}."


def render_memo(report) -> str:
    ledger = report.ledger
    lines: list[str] = []

    lines.append(f"# {report.name} ({report.symbol}) - token due diligence")
    lines.append("")
    lines.append(verdict_line(report))
    lines.append("")
    lines.append(f"Scanned {report.generated_at} on `{report.network}`.")
    lines.append("")
    lines.append("| Item | Value |")
    lines.append("|---|---|")
    if ledger.get("resolve.coingecko_id"):
        lines.append(_row("Coingecko id", ledger, "resolve.coingecko_id"))
    lines.append(f"| Mint | `{report.mint}` |")
    if report.primary_pool:
        lines.append(f"| Pool used for the flow checks | `{report.primary_pool}` {_cites(ledger, ['pool.address'])} |")
    lines.append("")

    lines.append("## Market snapshot")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    for label, key in MARKET_ROWS:
        lines.append(_row(label, ledger, key))
    lines.append("")

    lines.append("## Contract and holders")
    lines.append("")
    lines.append("| Check | Result |")
    lines.append("|---|---|")
    for label, key in CONTRACT_ROWS:
        lines.append(_row(label, ledger, key))
    lines.append("")

    findings = sorted(report.assessment.actionable, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), -f.score))
    lines.append("## Flags")
    lines.append("")
    if findings:
        for finding in findings:
            cite = _cites(ledger, finding.evidence_keys)
            lines.append(f"- **{finding.severity} . {finding.code} {finding.title}** - {finding.detail} {cite}".rstrip())
    else:
        lines.append("- No rule fired in this run. That is not an endorsement: it only means the checks the policy knows about came back clean.")
    lines.append("")

    gaps = report.assessment.gaps
    if gaps:
        lines.append("## Data gaps")
        lines.append("")
        for gap in gaps:
            cite = _cites(ledger, gap.evidence_keys)
            lines.append(f"- **{gap.code} {gap.title}**: {gap.detail} {cite}".rstrip())
        lines.append("")

    if findings:
        lines.append("## What would change this verdict")
        lines.append("")
        for finding in findings:
            remediation = REMEDIATION.get(finding.code)
            if remediation:
                cite = _cites(ledger, finding.evidence_keys)
                lines.append(f"- {finding.code}: {remediation}. {cite}".rstrip())
        lines.append("")

    lines.append("## How to read this")
    lines.append("")
    lines.append(
        "- Every figure above carries the source it came from; none of them is estimated, rounded up from memory, or generated by a language model."
        " The `[En]` marker points at the evidence entry with the endpoint, timestamp and URL, which the JSON output lists in full."
        " A value the providers did not return is printed with the reason, not as a zero."
    )
    lines.append(
        "- Thresholds (liquidity floor, concentration cap, drawdown band, pool-age window) are configuration, not data; `sentinel/config.py` and `.env.example` list them."
    )
    lines.append(
        "- The grade is the score band, capped by the worst finding (a medium flag cannot sit inside A, a high one inside B, a critical one inside C)."
        " A run that learned nothing is N/A rather than a middling grade."
    )
    lines.append("- A lower grade means more of the policy checks fired, not a prediction that the token will fall.")
    lines.append("")

    lines.append("## Sources")
    lines.append("")
    for source, where in ledger.sources():
        lines.append(f"- **{source}**: `{where}`")
    lines.append("")
    lines.append(
        "_Market and onchain data provided by [CoinGecko](https://www.coingecko.com) where marked; "
        "pool data from the Coingecko onchain API or, when that is unavailable, from the GeckoTerminal public API; "
        "Solana account data read from a public RPC node. Not investment advice._"
    )
    lines.append("")
    return "\n".join(lines)


def render_brief(reports: list) -> str:
    """A daily-style brief over several tokens, worst first."""
    lines = ["# Long-tail Solana scan", ""]
    lines.append("| Token | Mint | Grade | Score | Worst flag |")
    lines.append("|---|---|---|---|---|")
    for report in reports:
        worst = next((f for f in report.assessment.actionable), None)
        if report.grade == "N/A":
            worst_text = "not rated - nothing readable"
        else:
            worst_text = f"{worst.code} {worst.title}" if worst else "none"
        score = report.ledger.display("risk.score") if report.ledger.get("risk.score") else "n/a"
        lines.append(f"| {report.symbol} | `{report.mint[:6]}...` | {report.grade} | {score} | {worst_text} |")
    lines.append("")
    lines.append("Mints are shortened in the table only; the JSON output keeps them in full.")
    lines.append("")
    return "\n".join(lines)
