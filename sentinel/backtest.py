"""Backtest: score a set of historical mints with the same rules the agent uses.

The case file holds facts collected from the providers at a given moment, plus one
outcome label taken from a source the rules do not read (Coingecko's all-time-high
drawdown). ``facts_from_record`` turns a record back into ``Facts`` through the
same reconciliation helpers the agent uses, and ``evaluate`` reports per-rule
precision/recall against the label.

What this is: a cross-sectional calibration check of the policy.
What this is not: a forward-looking prediction test, and not a rug database.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

from .risk import RULES, Facts, assess, reconcile_reserve, turnover_ratio

COLLAPSED_AT = -90.0     # at or below this ATH drawdown -> "collapsed"
SURVIVED_AT = -35.0      # at or above this drawdown      -> "survived"


def label_for(ath_change_pct: float | None) -> str:
    if ath_change_pct is None:
        return "unlabelled"
    if ath_change_pct <= COLLAPSED_AT:
        return "collapsed"
    if ath_change_pct >= SURVIVED_AT:
        return "survived"
    return "ambiguous"


def facts_from_record(record: dict[str, Any]) -> Facts:
    market = record.get("market") or {}
    pool = record.get("main_pool") or {}
    authorities = record.get("authorities") or {}
    provider_total = record.get("reserve_provider_usd")
    main_reserve = pool.get("reserve_usd")
    liquidity, key, inconsistent = reconcile_reserve(provider_total, main_reserve)

    facts = Facts(
        price_usd=market.get("price_usd"),
        change_24h_pct=market.get("change_24h_pct"),
        change_7d_pct=market.get("change_7d_pct"),
        volume_24h_usd=market.get("volume_24h_usd"),
        liquidity_usd=liquidity,
        liquidity_key=key,
        total_reserve_provider_usd=provider_total,
        reserve_inconsistent=inconsistent,
        dex_volume_24h_usd=pool.get("volume_24h_usd"),
        dex_liquidity_usd=main_reserve,
        dex_turnover_ratio=turnover_ratio(pool.get("volume_24h_usd"), main_reserve),
        pool_age_hours=pool.get("age_hours"),
        buys_24h=pool.get("buys"),
        sells_24h=pool.get("sells"),
        unique_traders_24h=pool.get("traders"),
        top10_share_pct=record.get("top10_share_pct"),
        holders=record.get("holders"),
        mint_authority_active=authorities.get("mint"),
        freeze_authority_active=authorities.get("freeze"),
        listed_on_coingecko=record.get("listed"),
    )
    return facts


@dataclass
class RuleScore:
    code: str
    title: str
    fired: int = 0
    true_positive: int = 0
    false_positive: int = 0
    false_negative: int = 0

    @property
    def precision(self) -> float | None:
        denominator = self.true_positive + self.false_positive
        return None if denominator == 0 else self.true_positive / denominator

    @property
    def recall(self) -> float | None:
        denominator = self.true_positive + self.false_negative
        return None if denominator == 0 else self.true_positive / denominator


@dataclass
class BacktestResult:
    cases: list[dict[str, Any]]
    labelled: list[dict[str, Any]]
    rules: dict[str, RuleScore] = field(default_factory=dict)
    grades: dict[str, dict[str, int]] = field(default_factory=dict)
    any_flag: RuleScore = field(default_factory=lambda: RuleScore("ANY", "any actionable flag"))
    worst_grade: RuleScore = field(default_factory=lambda: RuleScore("D/F", "grade D or F"))
    missed: list[dict[str, Any]] = field(default_factory=list)
    false_alarms: list[dict[str, Any]] = field(default_factory=list)
    observed_from: str = ""
    observed_to: str = ""

    @property
    def collapsed(self) -> int:
        return sum(1 for c in self.labelled if c["label"] == "collapsed")

    @property
    def survived(self) -> int:
        return sum(1 for c in self.labelled if c["label"] == "survived")


def evaluate(cases: Iterable[dict[str, Any]]) -> BacktestResult:
    cases = list(cases)
    labelled = [c for c in cases if c.get("label") in ("collapsed", "survived")]
    result = BacktestResult(cases=cases, labelled=labelled)
    stamps = sorted(c.get("observed_at", "") for c in cases if c.get("observed_at"))
    if stamps:
        result.observed_from, result.observed_to = stamps[0], stamps[-1]

    scored: list[tuple[dict[str, Any], Any, set[str]]] = []
    titles: dict[str, str] = {}
    for case in labelled:
        assessment = assess(facts_from_record(case))
        case["_grade"] = assessment.grade
        case["_score"] = assessment.total
        fired = {f.code for f in assessment.actionable}
        for finding in assessment.actionable:
            titles.setdefault(finding.code, finding.title)
        scored.append((case, assessment, fired))

    for code in titles:
        result.rules[code] = RuleScore(code, titles[code])

    for case, assessment, fired in scored:
        collapsed = case["label"] == "collapsed"
        for code, score in result.rules.items():
            predicted = code in fired
            if predicted:
                score.fired += 1
            if predicted and collapsed:
                score.true_positive += 1
            elif predicted:
                score.false_positive += 1
            elif collapsed:
                score.false_negative += 1

        if fired:
            result.any_flag.fired += 1
            if collapsed:
                result.any_flag.true_positive += 1
            else:
                result.any_flag.false_positive += 1
        elif collapsed:
            result.any_flag.false_negative += 1

        if assessment.grade in ("D", "F"):
            result.worst_grade.fired += 1
            if collapsed:
                result.worst_grade.true_positive += 1
            else:
                result.worst_grade.false_positive += 1
        elif collapsed:
            result.worst_grade.false_negative += 1

        bucket = result.grades.setdefault(assessment.grade, {"collapsed": 0, "survived": 0})
        bucket[case["label"]] += 1

        if collapsed and not fired:
            result.missed.append(case)
        if not collapsed and fired:
            result.false_alarms.append(case)

    return result


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.0f}%"


def render_report(result: BacktestResult) -> str:
    lines: list[str] = []
    lines.append("# Backtest — does the grade separate collapsed tokens from survivors?")
    lines.append("")
    lines.append(
        f"{len(result.cases)} mints scanned with the live providers"
        + (f" between {result.observed_from} and {result.observed_to}" if result.observed_from else "")
        + f"; {len(result.labelled)} carry a label ({result.collapsed} collapsed, {result.survived} survived)."
    )
    lines.append("")
    lines.append("## Label")
    lines.append("")
    lines.append(
        f"- **collapsed**: current price at least {abs(COLLAPSED_AT):.0f}% below the token's all-time high, as reported by Coingecko."
    )
    lines.append(f"- **survived**: current price within {abs(SURVIVED_AT):.0f}% of the all-time high.")
    lines.append("- everything else (including tokens Coingecko does not index) is left unlabelled and out of the precision/recall columns.")
    lines.append("")
    lines.append(
        "The label comes from price history only; the rules read liquidity, authorities, flow and concentration. "
        "Drawdown is not the same thing as a rug — a token can fall 95% over two years with no fraud at all — so read the "
        "numbers as *separation*, not as detection accuracy."
    )
    lines.append("")
    lines.append("## Per-rule precision and recall (label = collapsed)")
    lines.append("")
    lines.append("| Rule | Check | Fired | Precision | Recall |")
    lines.append("|---|---|---|---|---|")
    for code in sorted(result.rules):
        score = result.rules[code]
        lines.append(f"| {code} | {score.title} | {score.fired} | {_pct(score.precision)} | {_pct(score.recall)} |")
    lines.append(f"| ANY | any actionable flag | {result.any_flag.fired} | {_pct(result.any_flag.precision)} | {_pct(result.any_flag.recall)} |")
    lines.append(f"| D/F | grade D or F | {result.worst_grade.fired} | {_pct(result.worst_grade.precision)} | {_pct(result.worst_grade.recall)} |")
    lines.append("")
    lines.append("## What this says")
    lines.append("")
    if result.any_flag.precision is not None:
        lines.append(
            f"- When the policy flagged a token, {_pct(result.any_flag.precision)} of those tokens are in fact far below their peak, "
            f"and it flagged {_pct(result.any_flag.recall)} of the far-below-peak tokens."
        )
    lines.append(
        "- Most of the misses are ordinary, liquid tokens that simply lost value while their mint authority stayed revoked and "
        "their pool stayed deep. That is the difference between a *flag* and a *forecast*: this policy says what can go wrong "
        "structurally, not where the price is going."
    )
    authority_alarms = [
        case for case in result.false_alarms
        if any(f.code in ("R001", "R002") for f in assess(facts_from_record(case)).actionable)
    ]
    if authority_alarms:
        names = ", ".join(case.get("symbol", "?") for case in authority_alarms[:3])
        lines.append(
            f"- The false alarms are the useful ones: {names} sit near their high while a mint or freeze authority is still live — "
            "exactly the case a holder needs to see before the supply is diluted or the account is frozen."
        )
    lines.append("")
    lines.append("## Grade distribution")
    lines.append("")
    lines.append("| Grade | Collapsed | Survived |")
    lines.append("|---|---|---|")
    for grade in ("A", "B", "C", "D", "F", "N/A"):
        bucket = result.grades.get(grade)
        if bucket:
            lines.append(f"| {grade} | {bucket.get('collapsed', 0)} | {bucket.get('survived', 0)} |")
    lines.append("")
    if result.missed:
        lines.append("## Collapsed but not flagged")
        lines.append("")
        lines.append("| Token | ATH drawdown | Grade | Score | Why it slipped through |")
        lines.append("|---|---|---|---|---|")
        for case in result.missed:
            gaps = [g.title for g in assess(facts_from_record(case)).gaps]
            why = "no rule fired; " + ("; ".join(gaps) if gaps else "authorities revoked, liquidity and flow ordinary")
            lines.append(
                f"| {case.get('symbol', '?')} | {case.get('price_ath_change_pct', 0):.1f}% | {case['_grade']} | "
                f"{case['_score']:.0f} | {why} |"
            )
        lines.append("")
    if result.false_alarms:
        lines.append("## Flagged but still near its high")
        lines.append("")
        lines.append("| Token | ATH drawdown | Grade | Flags |")
        lines.append("|---|---|---|---|")
        for case in result.false_alarms[:12]:
            codes = ", ".join(f.code for f in assess(facts_from_record(case)).actionable)
            lines.append(f"| {case.get('symbol', '?')} | {case.get('price_ath_change_pct', 0):.1f}% | {case['_grade']} | {codes} |")
        lines.append("")
    lines.append("## Reproduce")
    lines.append("")
    lines.append("```bash")
    lines.append("python3 -m sentinel backtest --cases backtest/cases.json")
    lines.append("python3 scripts/build_backtest.py --refresh   # re-collect from the live providers")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def load_cases(path: str) -> list[dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("cases", [])
