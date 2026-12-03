"""Deterministic risk rules.

Every rule is a pure function of ``Facts`` (already-normalised numbers), the
thresholds and the ledger keys that back the reasoning.  No rule invents a
number: when a fact is unknown the rule stays silent and the agent records a
data gap instead.

Two properties matter for the grade to mean anything:

* the score is the sum of the policy checks that fired (bands below), and
* the letter cannot promise more than the findings support.  A medium flag
  caps the grade at B, a high one at C, a critical one at D, and a run that
  learned nothing about the token is not rated at all instead of being handed
  a middling grade.  Missing data is a finding, not a pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .config import Thresholds


@dataclass
class Facts:
    price_usd: float | None = None
    change_24h_pct: float | None = None
    change_7d_pct: float | None = None
    liquidity_usd: float | None = None
    liquidity_key: str = "pool.reserve_usd"
    volume_24h_usd: float | None = None          # all venues (Coingecko summary)
    dex_volume_24h_usd: float | None = None      # main-pool volume from the pools endpoint
    dex_liquidity_usd: float | None = None       # the same pool's reserve
    dex_turnover_ratio: float | None = None      # dex_volume / dex_liquidity
    total_reserve_provider_usd: float | None = None
    reserve_inconsistent: bool = False
    top10_share_pct: float | None = None
    mint_authority_active: bool | None = None
    freeze_authority_active: bool | None = None
    pool_age_hours: float | None = None
    buys_24h: int | None = None
    sells_24h: int | None = None
    unique_traders_24h: int | None = None
    holders: int | None = None
    listed_on_coingecko: bool | None = None


@dataclass
class Finding:
    code: str
    severity: str
    title: str
    detail: str
    score: float
    evidence_keys: list[str] = field(default_factory=list)

    @property
    def is_data_gap(self) -> bool:
        return self.severity == "info"


@dataclass
class Assessment:
    total: float
    grade: str
    findings: list[Finding]

    @property
    def actionable(self) -> list[Finding]:
        return [f for f in self.findings if not f.is_data_gap]

    @property
    def gaps(self) -> list[Finding]:
        return [f for f in self.findings if f.is_data_gap]

    def by_code(self, code: str) -> Finding | None:
        for finding in self.findings:
            if finding.code == code:
                return finding
        return None

    @property
    def unanswered(self) -> bool:
        """Nothing at all was learned: no price, no reserve, no readable mint."""
        return self.grade == "N/A"

    def summary(self) -> str:
        """One sentence a judge can check against the Flags section below."""
        if self.unanswered:
            return (
                "insufficient data - no price, no pool reserve and no readable mint account were returned, "
                "so this token is not rated"
            )
        flags = self.actionable
        if not flags:
            if self.gaps:
                # A clean sheet with holes in it is not the same as a clean sheet.
                count = len(self.gaps)
                noun = "data gap remains" if count == 1 else "data gaps remain"
                return f"no material risk flags, though {count} {noun}"
            return "no material risk flags"
        counts: list[tuple[str, int]] = []
        for severity in ("critical", "high", "medium", "low"):
            number = sum(1 for f in flags if f.severity == severity)
            if number:
                counts.append((severity, number))
        breakdown = ", ".join(f"{n} {severity}" for severity, n in counts)
        noun = "flag" if len(flags) == 1 else "flags"
        codes = ", ".join(f"{f.code} {f.title[0].lower() + f.title[1:]}" for f in flags)
        head = f"{len(flags)} {noun}" if len(flags) == 1 else f"{len(flags)} {noun} ({breakdown})"
        return f"{head}: {codes}"


Rule = Callable[[Facts, Thresholds], Finding | None]


def _severity(score: float) -> str:
    if score >= 25:
        return "critical"
    if score >= 15:
        return "high"
    if score >= 8:
        return "medium"
    if score > 0:
        return "low"
    return "info"


def _finding(code: str, title: str, detail: str, score: float, keys: list[str]) -> Finding:
    return Finding(code=code, severity=_severity(score), title=title, detail=detail, score=score, evidence_keys=keys)


def reconcile_reserve(provider_total: float | None, main_reserve: float | None) -> tuple[float | None, str, bool]:
    """Which reserve figure the liquidity checks use, and whether the sources disagree.

    A "total across pools" smaller than the reserve of one of those pools cannot
    be true; the pool figure wins and the caller records the disagreement.
    """
    if main_reserve is not None and provider_total is not None and main_reserve > provider_total:
        return main_reserve, "pool.reserve_usd", True
    if provider_total is not None:
        return provider_total, "onchain.reserve_usd", False
    if main_reserve is not None:
        return main_reserve, "pool.reserve_usd", False
    return None, "pool.reserve_usd", False


def turnover_ratio(pool_volume: float | None, pool_reserve: float | None) -> float | None:
    """24h volume of one pool over that same pool's reserve."""
    if pool_volume is None or not pool_reserve or pool_reserve <= 0:
        return None
    return pool_volume / pool_reserve


def rule_mint_authority(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.mint_authority_active is not True:
        return None
    return _finding(
        "R001",
        "Mint authority still active",
        "The mint can still issue new supply, so the reported supply is not a hard cap.",
        40.0,
        ["mint.authority"],
    )


def rule_freeze_authority(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.freeze_authority_active is not True:
        return None
    return _finding(
        "R002",
        "Freeze authority still active",
        "The issuer can freeze holder token accounts, which blocks selling.",
        25.0,
        ["mint.freeze_authority"],
    )


def rule_thin_liquidity(facts: Facts, thresholds: Thresholds) -> Finding | None:
    liquidity = facts.liquidity_usd
    if liquidity is None or liquidity >= thresholds.min_liquidity_usd:
        return None
    if liquidity <= 0:
        return _finding(
            "R003",
            "No measurable liquidity",
            "No pool reserve was reported, so an exit at any size is doubtful.",
            30.0,
            [facts.liquidity_key],
        )
    shortfall = 1.0 - (liquidity / thresholds.min_liquidity_usd)
    score = min(30.0, 12.0 + 18.0 * max(0.0, shortfall))
    return _finding(
        "R003",
        "Thin liquidity",
        (
            f"Reserve is below the {int(thresholds.min_liquidity_usd):,} USD working floor; "
            "slippage on exit grows quickly with position size."
        ),
        round(score, 1),
        [facts.liquidity_key],
    )


def rule_holder_concentration(facts: Facts, thresholds: Thresholds) -> Finding | None:
    share = facts.top10_share_pct
    if share is None or share <= thresholds.max_top10_pct:
        return None
    room = max(1e-6, 100.0 - thresholds.max_top10_pct)
    score = min(25.0, 15.0 + 10.0 * min(1.0, (share - thresholds.max_top10_pct) / room))
    return _finding(
        "R004",
        "Concentrated top accounts",
        (
            f"Top token accounts hold more than {thresholds.max_top10_pct:.0f}% of supply; "
            "a few wallets can move the price."
        ),
        round(score, 1),
        ["holders.top10_share"],
    )


def rule_price_drop(facts: Facts, thresholds: Thresholds) -> Finding | None:
    change = facts.change_24h_pct
    if change is None or change > -thresholds.price_drop_24h_pct:
        return None
    depth = min(1.0, (abs(change) - thresholds.price_drop_24h_pct) / max(thresholds.price_drop_24h_pct, 1e-6))
    score = min(15.0, 8.0 + 7.0 * depth)
    return _finding(
        "R005",
        "Sharp 24h drawdown",
        f"Price fell more than {thresholds.price_drop_24h_pct:.0f}% in 24h, outside the calm band the policy allows.",
        round(score, 1),
        ["price.change_24h"],
    )


def rule_young_pool(facts: Facts, thresholds: Thresholds) -> Finding | None:
    age = facts.pool_age_hours
    if age is None or age >= thresholds.young_pool_hours:
        return None
    return _finding(
        "R006",
        "Very young pool",
        f"The main pool is younger than {thresholds.young_pool_hours:.0f}h; price discovery and holder set are still forming.",
        10.0,
        ["pool.age_hours"],
    )


def rule_churn(facts: Facts, thresholds: Thresholds) -> Finding | None:
    """Turnover of one pool against that same pool's reserve.

    Comparing the all-venue 24h volume (which includes CEX flow) with a single
    DEX pool's reserve is not a turnover at all: any token with a large CEX
    book trips it.  The pools endpoint reports the pool's own 24h volume, so
    the ratio is DEX volume over DEX reserve, from one snapshot.
    """
    ratio = facts.dex_turnover_ratio
    if ratio is None or ratio < thresholds.churn_ratio:
        return None
    return _finding(
        "R007",
        "Volume far above the pool's reserve",
        (
            f"24h volume on the deepest pool is {ratio:.2f}x that pool's reserve, which fits rotation "
            "and wash-like churn more than steady demand."
        ),
        8.0,
        ["pool.volume_24h_usd", "pool.reserve_usd"],
    )


def rule_sell_pressure(facts: Facts, thresholds: Thresholds) -> Finding | None:
    buys, sells = facts.buys_24h, facts.sells_24h
    if buys is None or sells is None:
        return None
    if sells < 5 or sells <= buys * thresholds.sell_pressure_ratio:
        return None
    return _finding(
        "R010",
        "Sell-side heavy flow",
        f"Sells outnumbered buys by more than {thresholds.sell_pressure_ratio:.1f}x over 24h.",
        6.0,
        ["txns.sells_24h", "txns.buys_24h"],
    )


def rule_low_trader_count(facts: Facts, thresholds: Thresholds) -> Finding | None:
    traders = facts.unique_traders_24h
    if traders is None or traders >= thresholds.min_unique_traders_24h:
        return None
    return _finding(
        "R011",
        "Few unique traders",
        f"Fewer than {thresholds.min_unique_traders_24h} unique traders in 24h; the market is a handful of wallets.",
        5.0,
        ["txns.unique_traders_24h"],
    )


def rule_not_listed(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.listed_on_coingecko is not False:
        return None
    return _finding(
        "R009",
        "Not indexed by Coingecko",
        "No Coingecko coin record exists for this mint yet, so only onchain data is available.",
        12.0,
        ["resolve.coingecko_id"],
    )


def rule_authority_unknown(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.mint_authority_active is not None:
        return None
    return _finding(
        "R012",
        "Mint authority unknown",
        "The mint account could not be read, so the supply cap could not be verified either way.",
        15.0,
        ["mint.authority"],
    )


def rule_no_market_data(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.price_usd is not None or facts.liquidity_usd is not None:
        return None
    return _finding(
        "R013",
        "No market data at all",
        "Neither a price nor a pool reserve could be read, so nothing in this memo is priced.",
        20.0,
        ["price.usd", "pool.reserve_usd"],
    )


def rule_holder_data_missing(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.top10_share_pct is not None:
        return None
    return _finding(
        "R008",
        "Holder concentration unknown",
        "Largest token accounts could not be read in this run, so concentration was not scored.",
        0.0,
        ["holders.top10_share"],
    )


def rule_holder_count_missing(facts: Facts, _: Thresholds) -> Finding | None:
    if facts.holders is not None:
        return None
    return _finding(
        "R014",
        "Holder count unavailable",
        "The onchain provider returned no holder count for this token, so holder breadth was not scored either.",
        0.0,
        ["holders.count"],
    )


def rule_reserve_inconsistent(facts: Facts, _: Thresholds) -> Finding | None:
    if not facts.reserve_inconsistent:
        return None
    return _finding(
        "R015",
        "Reserve totals disagree",
        (
            "The token endpoint's total reserve is smaller than the reserve of its own deepest pool, which is "
            "arithmetically impossible; the pool figure was used for the liquidity checks."
        ),
        0.0,
        ["onchain.reserve_usd", "pool.reserve_usd"],
    )


RULES: tuple[Rule, ...] = (
    rule_mint_authority,
    rule_freeze_authority,
    rule_thin_liquidity,
    rule_holder_concentration,
    rule_price_drop,
    rule_young_pool,
    rule_churn,
    rule_sell_pressure,
    rule_low_trader_count,
    rule_not_listed,
    rule_authority_unknown,
    rule_no_market_data,
    rule_holder_data_missing,
    rule_holder_count_missing,
    rule_reserve_inconsistent,
)

GRADE_BANDS = ((15.0, "A"), (35.0, "B"), (55.0, "C"), (75.0, "D"))
GRADE_ORDER = ("A", "B", "C", "D", "F")
# The worst finding a band's wording still allows: A says "no material risk
# flags", so one medium flag cannot sit inside it.
SEVERITY_CAP = {"low": "A", "medium": "B", "high": "C", "critical": "D"}


def grade_for(total: float) -> str:
    for limit, letter in GRADE_BANDS:
        if total < limit:
            return letter
    return "F"


def _cap(grade: str, findings: list[Finding]) -> str:
    worst = "A"
    for finding in findings:
        cap = SEVERITY_CAP.get(finding.severity)
        if cap and GRADE_ORDER.index(cap) > GRADE_ORDER.index(worst):
            worst = cap
    return grade if GRADE_ORDER.index(grade) >= GRADE_ORDER.index(worst) else worst


def is_unanswerable(facts: Facts) -> bool:
    """True when the run could not establish anything about the token."""
    return facts.price_usd is None and facts.liquidity_usd is None and facts.mint_authority_active is None


def assess(facts: Facts, thresholds: Thresholds | None = None) -> Assessment:
    thresholds = thresholds or Thresholds()
    findings = [f for rule in RULES if (f := rule(facts, thresholds)) is not None]
    findings.sort(key=lambda f: (-f.score, f.code))
    total = min(100.0, round(sum(f.score for f in findings), 1))
    if is_unanswerable(facts):
        return Assessment(total=total, grade="N/A", findings=findings)
    return Assessment(total=total, grade=_cap(grade_for(total), findings), findings=findings)
