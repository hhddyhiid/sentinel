"""The agent: gather facts, write evidence, score, render.

The pipeline is deliberately boring and inspectable - a fixed sequence of
steps, each one either producing evidence or recording why it could not.  There
is no free-form generation anywhere, which is what makes "every number is
traceable" testable rather than aspirational.

Two reconciliation rules live here because they are facts about the sources,
not about risk:

* an all-venue volume divided by one DEX pool's reserve is not a turnover, so
  the churn check uses the pool's own 24h volume against that pool's reserve;
* a "total reserve" smaller than the reserve of one of its own pools is
  impossible, so the pool figure becomes the liquidity input and the
  disagreement is reported as a data gap instead of being averaged away.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .clock import Clock, hours_between, now_iso, utcnow
from .config import Settings
from .errors import HttpError, PlanNotAllowed, ProviderUnavailable, RateLimited, RpcError
from .evidence import EvidenceLedger
from .risk import Assessment, Facts, assess, reconcile_reserve, turnover_ratio
from .sources.coingecko import CoingeckoClient
from .sources.geckoterminal import GeckoTerminalClient
from .sources.solana import SolanaRpcClient


@dataclass
class Step:
    name: str
    status: str          # ok | degraded | failed | skipped
    detail: str
    source: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"step": self.name, "status": self.status, "detail": self.detail, "source": self.source}


@dataclass
class Report:
    mint: str
    network: str
    name: str
    symbol: str
    grade: str
    score: float
    assessment: Assessment
    ledger: EvidenceLedger
    steps: list[Step] = field(default_factory=list)
    memo: str = ""
    generated_at: str = ""
    primary_pool: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "mint": self.mint,
            "network": self.network,
            "name": self.name,
            "symbol": self.symbol,
            "grade": self.grade,
            "score": self.score,
            "generated_at": self.generated_at,
            "primary_pool": self.primary_pool,
            "findings": [
                {
                    "code": f.code,
                    "severity": f.severity,
                    "title": f.title,
                    "detail": f.detail,
                    "score": f.score,
                    "evidence": f.evidence_keys,
                }
                for f in self.assessment.findings
            ],
            "steps": [s.as_dict() for s in self.steps],
            "evidence": [
                {
                    "id": e.id,
                    "key": e.key,
                    "label": e.label,
                    "value": e.value,
                    "unit": e.unit,
                    "source": e.source,
                    "endpoint": e.endpoint,
                    "as_of": e.as_of,
                    "url": e.url,
                    "missing_reason": e.missing_reason,
                }
                for e in self.ledger.entries
            ],
        }


class DueDiligenceAgent:
    def __init__(
        self,
        settings: Settings,
        coingecko: CoingeckoClient,
        geckoterminal: GeckoTerminalClient,
        solana: SolanaRpcClient,
        clock: Clock = utcnow,
    ) -> None:
        self.settings = settings
        self.coingecko = coingecko
        self.geckoterminal = geckoterminal
        self.solana = solana
        self.clock = clock

    # ------------------------------------------------------------------ #
    def scan(self, mint: str) -> Report:
        ledger = EvidenceLedger()
        steps: list[Step] = []
        generated_at = now_iso(self.clock)
        facts = Facts()

        coin, coin_meta = self._resolve(mint, ledger, steps, facts)
        self._market(coin, coin_meta, ledger, steps, facts)
        onchain_source = self._onchain_token(mint, ledger, steps, coin, facts)
        self._pools(mint, ledger, steps, facts, onchain_source)
        self._supply(mint, ledger, steps, facts)
        self._holders(mint, ledger, steps, facts)
        self._derived(ledger, steps, generated_at)

        assessment = assess(facts, self.settings.thresholds)
        ledger.add(
            "risk.score",
            "Risk score",
            assessment.total,
            unit="score",
            source="Sentinel policy",
            endpoint="rules-v1",
            as_of=generated_at,
            missing_reason="derived from the rules above, not a market data point",
        )
        report = Report(
            mint=mint,
            network=self.settings.network,
            name=ledger.value_of("resolve.name") or "Unknown token",
            symbol=ledger.value_of("resolve.symbol") or "?",
            grade=assessment.grade,
            score=assessment.total,
            assessment=assessment,
            ledger=ledger,
            steps=steps,
            generated_at=generated_at,
            primary_pool=str(ledger.value_of("pool.address") or ""),
        )
        from .memo import render_memo

        report.memo = render_memo(report)
        return report

    # ------------------------------------------------------------------ #
    def _resolve(self, mint: str, ledger: EvidenceLedger, steps: list[Step], facts: Facts) -> tuple[dict[str, Any] | None, Any]:
        try:
            coin, meta = self.coingecko.coin_by_contract(self.settings.network, mint)
        except (RateLimited, HttpError) as exc:
            steps.append(Step("resolve.coingecko", "degraded", f"lookup failed: {type(exc).__name__}", "CoinGecko"))
            self._mark(
                ledger,
                "resolve.listed",
                "Indexed by Coingecko",
                None,
                "bool",
                "CoinGecko",
                "/coins/{platform}/contract/{address}",
                now_iso(self.clock),
                reason=type(exc).__name__,
            )
            facts.listed_on_coingecko = None
            return None, None
        if coin is None:
            steps.append(Step("resolve.coingecko", "ok", "not indexed - continuing with onchain data only", "CoinGecko"))
            lookup_url = f"{self.settings.coingecko_base_url}/coins/{self.settings.network}/contract/{mint}"
            ledger.add(
                "resolve.listed",
                "Indexed by Coingecko",
                False,
                unit="bool",
                source="CoinGecko",
                endpoint="/coins/{platform}/contract/{address}",
                as_of=now_iso(self.clock),
                url=lookup_url,
            )
            ledger.add(
                "resolve.coingecko_id",
                "Coingecko coin id",
                "none",
                source="CoinGecko",
                endpoint="/coins/{platform}/contract/{address}",
                as_of=now_iso(self.clock),
                url=lookup_url,
                missing_reason="not indexed",
            )
            facts.listed_on_coingecko = False
            return None, None

        steps.append(Step("resolve.coingecko", "ok", f"resolved to coin id '{coin['id']}'", "CoinGecko"))
        ledger.add(
            "resolve.listed",
            "Indexed by Coingecko",
            True,
            unit="bool",
            source="CoinGecko",
            endpoint=meta.endpoint if meta else "/coins/{platform}/contract/{address}",
            as_of=meta.as_of if meta else now_iso(self.clock),
            url=meta.url if meta else "",
        )
        ledger.add(
            "resolve.coingecko_id",
            "Coingecko coin id",
            coin["id"],
            source="CoinGecko",
            endpoint=meta.endpoint if meta else "",
            as_of=meta.as_of if meta else now_iso(self.clock),
            url=meta.url if meta else "",
        )
        ledger.add(
            "resolve.name",
            "Token name",
            coin["name"],
            source="CoinGecko",
            endpoint=meta.endpoint if meta else "/coins/{platform}/contract/{address}",
            as_of=meta.as_of if meta else now_iso(self.clock),
            url=meta.url if meta else "",
        )
        ledger.add(
            "resolve.symbol",
            "Ticker",
            coin["symbol"],
            source="CoinGecko",
            endpoint=meta.endpoint if meta else "/coins/{platform}/contract/{address}",
            as_of=meta.as_of if meta else now_iso(self.clock),
            url=meta.url if meta else "",
        )
        facts.listed_on_coingecko = True
        return coin, meta

    # ------------------------------------------------------------------ #
    def _market(self, coin: dict[str, Any] | None, coin_meta: Any, ledger: EvidenceLedger, steps: list[Step], facts: Facts) -> None:
        fields = (
            ("price.usd", "Price (USD)", "usd", "price_usd"),
            ("market.cap_usd", "Market cap", "usd_compact", "market_cap_usd"),
            ("market.fdv_usd", "Fully diluted valuation", "usd_compact", "fdv_usd"),
            ("volume.usd_24h", "24h volume (all venues)", "usd_compact", "volume_24h_usd"),
            ("price.change_24h", "24h price change", "pct", "change_24h_pct"),
            ("price.change_7d", "7d price change", "pct", "change_7d_pct"),
            ("price.ath_usd", "All-time high", "usd", "ath_usd"),
            ("price.ath_change", "From all-time high", "pct", "ath_change_pct"),
        )
        now = now_iso(self.clock)
        if coin is None:
            steps.append(Step("market.coingecko", "skipped", "token is not indexed by Coingecko", "CoinGecko"))
            for key, label, unit, _ in fields:
                self._mark(
                    ledger, key, label, None, unit, "CoinGecko", "/coins/{platform}/contract/{address}", now,
                    reason="not indexed by Coingecko",
                )
            return

        market = coin.get("market")
        meta = coin_meta
        if market is not None and meta is not None:
            # The contract lookup already returns market_data, so the second call
            # (and one more chance of a 429) is skipped.
            steps.append(Step("market.coingecko", "ok", "market fields taken from the contract lookup", "CoinGecko"))
        else:
            try:
                market, meta = self.coingecko.coin_market(coin["id"])
            except (RateLimited, HttpError) as exc:
                steps.append(Step("market.coingecko", "degraded", f"market data failed: {type(exc).__name__}", "CoinGecko"))
                for key, label, unit, _ in fields:
                    self._mark(ledger, key, label, None, unit, "CoinGecko", f"/coins/{coin['id']}", now, reason=type(exc).__name__)
                return

        as_of = market.get("last_updated") or meta.as_of
        for key, label, unit, field_name in fields:
            value = market.get(field_name)
            if value is None:
                self._mark(ledger, key, label, None, unit, "CoinGecko", meta.endpoint, as_of, reason="field absent", url=meta.url)
            else:
                ledger.add(key, label, value, unit=unit, source="CoinGecko", endpoint=meta.endpoint, as_of=str(as_of), url=meta.url)
        facts.price_usd = market.get("price_usd")
        facts.change_24h_pct = market.get("change_24h_pct")
        facts.change_7d_pct = market.get("change_7d_pct")
        facts.volume_24h_usd = market.get("volume_24h_usd")
        if not any(step.name == "market.coingecko" and step.status == "ok" for step in steps):
            steps.append(Step("market.coingecko", "ok", "price, market cap, volume and change fields recorded", "CoinGecko"))

        if facts.change_7d_pct is None:
            self._chart_fallback(coin["id"], ledger, steps, facts)

    def _chart_fallback(self, coin_id: str, ledger: EvidenceLedger, steps: list[Step], facts: Facts) -> None:
        try:
            points, meta = self.coingecko.market_chart(coin_id, days=7, interval="daily")
        except (RateLimited, HttpError) as exc:
            steps.append(Step("market.chart", "degraded", f"chart failed: {type(exc).__name__}", "CoinGecko"))
            return
        if len(points) < 2:
            steps.append(Step("market.chart", "degraded", "fewer than two price points returned", "CoinGecko"))
            return
        first, last = points[0][1], points[-1][1]
        if first:
            change = (last - first) / first * 100.0
            ledger.add(
                "price.change_7d",
                "7d price change",
                round(change, 2),
                unit="pct",
                source="CoinGecko",
                endpoint=meta.endpoint,
                as_of=meta.as_of,
                url=meta.url,
                replace=True,
            )
            facts.change_7d_pct = round(change, 2)
            steps.append(Step("market.chart", "ok", f"{len(points)} daily points; 7d change computed from the chart", "CoinGecko"))

    # ------------------------------------------------------------------ #
    def _onchain_token(self, mint: str, ledger: EvidenceLedger, steps: list[Step], coin: dict[str, Any] | None, facts: Facts) -> str:
        """Returns which provider supplied onchain stats: 'coingecko', 'geckoterminal' or 'none'."""
        try:
            token, meta = self.coingecko.onchain_token(self.settings.network, mint)
            self._record_onchain_token(ledger, token, "CoinGecko", meta, facts)
            holders = token.get("holders")
            steps.append(
                Step(
                    "onchain.coingecko",
                    "ok",
                    "onchain token stats from Coingecko" if holders is not None else "onchain stats returned without a holder count",
                    "CoinGecko",
                )
            )
            self._ensure_identity(ledger, token, "CoinGecko", meta)
            return "coingecko"
        except (PlanNotAllowed, RateLimited, HttpError) as exc:
            detail = "API key/plan refused the onchain endpoint" if isinstance(exc, PlanNotAllowed) else f"onchain endpoint failed: {type(exc).__name__}"
            steps.append(Step("onchain.coingecko", "degraded", detail, "CoinGecko"))

        try:
            token, meta = self.geckoterminal.token(self.settings.network, mint)
            steps.append(Step("onchain.fallback", "degraded", "pool facts taken from GeckoTerminal public API", "GeckoTerminal"))
            self._record_onchain_token(ledger, token, "GeckoTerminal", meta, facts)
            self._ensure_identity(ledger, token, "GeckoTerminal", meta)
            return "geckoterminal"
        except (RateLimited, HttpError) as exc:
            steps.append(Step("onchain.fallback", "failed", f"GeckoTerminal also failed: {type(exc).__name__}", "GeckoTerminal"))
            now = now_iso(self.clock)
            self._mark(ledger, "holders.count", "Holder count", None, "int", "CoinGecko / GeckoTerminal", "/onchain/tokens/{address}", now, reason="onchain provider unavailable")
            # Both providers are down, so the reserve row gets a named gap too: the
            # memo's rule is that every row carries an evidence id, and "not
            # recorded in this run" (no id) is how that rule used to break here.
            self._mark(
                ledger,
                "onchain.reserve_usd",
                "Total reserve (token endpoint)",
                None,
                "usd_compact",
                "CoinGecko / GeckoTerminal",
                "/onchain/tokens/{address}",
                now,
                reason="onchain provider unavailable",
            )
            return "none"

    def _record_onchain_token(self, ledger: EvidenceLedger, token: dict[str, Any], source: str, meta, facts: Facts) -> None:
        """Total reserve and holder count, recorded even when the provider omits them."""
        reserve = token.get("total_reserve_in_usd")
        if reserve is not None:
            ledger.add(
                "onchain.reserve_usd",
                "Total reserve (token endpoint)",
                reserve,
                unit="usd_compact",
                source=source,
                endpoint=meta.endpoint,
                as_of=meta.as_of,
                url=meta.url,
            )
            facts.total_reserve_provider_usd = reserve
        else:
            self._mark(ledger, "onchain.reserve_usd", "Total reserve (token endpoint)", None, "usd_compact", source, meta.endpoint, meta.as_of, reason="field absent", url=meta.url)

        holders = token.get("holders")
        if holders is not None:
            ledger.add("holders.count", "Holder count", holders, unit="int", source=source, endpoint=meta.endpoint, as_of=meta.as_of, url=meta.url)
            facts.holders = int(holders)
        else:
            self._mark(
                ledger,
                "holders.count",
                "Holder count",
                None,
                "int",
                source,
                meta.endpoint,
                meta.as_of,
                reason="provider did not return a holder count",
                url=meta.url,
            )

    # ------------------------------------------------------------------ #
    def _pools(self, mint: str, ledger: EvidenceLedger, steps: list[Step], facts: Facts, source: str) -> None:
        pools: list[dict[str, Any]] = []
        meta = None
        try:
            if source == "coingecko":
                pools, meta = self.coingecko.onchain_pools(self.settings.network, mint)
            elif source == "geckoterminal":
                pools, meta = self.geckoterminal.token_pools(self.settings.network, mint)
        except (RateLimited, HttpError, ProviderUnavailable) as exc:
            steps.append(Step("pools", "degraded", f"pool list failed: {type(exc).__name__}", source))
        else:
            if pools:
                steps.append(
                    Step(
                        "pools",
                        "ok" if source == "coingecko" else "degraded",
                        f"{len(pools)} pool(s); using the deepest by reserve",
                        "CoinGecko" if source == "coingecko" else "GeckoTerminal",
                    )
                )

        now = now_iso(self.clock)
        if not pools:
            pool_source = source if source in ("coingecko", "geckoterminal") else "none"
            for key, label, unit, reason in (
                ("pool.count", "Pools found", "int", "no pool data"),
                ("pool.address", "Main pool", "", "no pool data"),
                ("pool.reserve_usd", "Reserve, deepest pool", "usd_compact", "no pool data"),
                ("pool.age_hours", "Pool age", "hours", "no pool data"),
                ("pool.volume_24h_usd", "Main-pool volume (24h)", "usd_compact", "no pool data"),
                ("volume.dex_24h", "24h volume, listed DEX pools", "usd_compact", "no pool data"),
                ("txns.buys_24h", "Buys (24h)", "int", "no pool data"),
                ("txns.sells_24h", "Sells (24h)", "int", "no pool data"),
                ("txns.unique_traders_24h", "Unique traders (24h)", "int", "no pool data"),
            ):
                self._mark(
                    ledger, key, label, None, unit,
                    "CoinGecko" if pool_source == "coingecko" else "GeckoTerminal" if pool_source == "geckoterminal" else "CoinGecko / GeckoTerminal",
                    "/pools", now, reason=reason,
                )
            if facts.total_reserve_provider_usd is not None:
                facts.liquidity_usd = facts.total_reserve_provider_usd
                facts.liquidity_key = "onchain.reserve_usd"
            return

        pools_sorted = sorted(pools, key=lambda p: p.get("reserve_usd") or 0.0, reverse=True)
        main = pools_sorted[0]
        pool_source = "CoinGecko" if source == "coingecko" else "GeckoTerminal"
        endpoint = meta.endpoint if meta else "/pools"
        url = meta.url if meta else ""
        as_of = meta.as_of if meta else now

        ledger.add("pool.count", "Pools found", len(pools), unit="int", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)
        ledger.add("pool.address", "Main pool", main.get("address") or "", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)

        reserve = main.get("reserve_usd")
        if reserve is None:
            self._mark(ledger, "pool.reserve_usd", "Reserve, deepest pool", None, "usd_compact", pool_source, endpoint, as_of, reason="field absent", url=url)
        else:
            ledger.add("pool.reserve_usd", "Reserve, deepest pool", reserve, unit="usd_compact", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)

        main_volume = main.get("volume_24h_usd")
        if main_volume is not None:
            ledger.add("pool.volume_24h_usd", "Main-pool volume (24h)", main_volume, unit="usd_compact", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)
        else:
            self._mark(ledger, "pool.volume_24h_usd", "Main-pool volume (24h)", None, "usd_compact", pool_source, endpoint, as_of, reason="field absent", url=url)

        dex_volumes = [p.get("volume_24h_usd") for p in pools if p.get("volume_24h_usd") is not None]
        if dex_volumes:
            ledger.add("volume.dex_24h", "24h volume, listed DEX pools", sum(dex_volumes), unit="usd_compact", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)
        else:
            self._mark(ledger, "volume.dex_24h", "24h volume, listed DEX pools", None, "usd_compact", pool_source, endpoint, as_of, reason="field absent", url=url)

        if main.get("pool_created_at"):
            age = hours_between(main["pool_created_at"], self.clock())
            if age is not None:
                ledger.add("pool.age_hours", "Pool age", round(age, 2), unit="hours", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)
                facts.pool_age_hours = age
        else:
            self._mark(ledger, "pool.age_hours", "Pool age", None, "hours", pool_source, endpoint, as_of, reason="pool creation time absent", url=url)

        txns = main.get("transactions_24h") or {}
        for key, label, field_name in (
            ("txns.buys_24h", "Buys (24h)", "buys"),
            ("txns.sells_24h", "Sells (24h)", "sells"),
            ("txns.unique_traders_24h", "Unique traders (24h)", "unique_traders"),
        ):
            value = txns.get(field_name)
            if value is None:
                self._mark(ledger, key, label, None, "int", pool_source, endpoint, as_of, reason="field absent from the pool response", url=url)
            else:
                ledger.add(key, label, value, unit="int", source=pool_source, endpoint=endpoint, as_of=as_of, url=url)
                if key == "txns.buys_24h":
                    facts.buys_24h = int(value)
                elif key == "txns.sells_24h":
                    facts.sells_24h = int(value)
                else:
                    facts.unique_traders_24h = int(value)

        if facts.price_usd is None and main.get("price_usd") is not None:
            ledger.add("price.usd", "Price (USD)", main["price_usd"], unit="usd", source=pool_source, endpoint=endpoint, as_of=as_of, url=url, replace=True)
            facts.price_usd = main["price_usd"]
        if facts.change_24h_pct is None and main.get("change_24h_pct") is not None:
            ledger.add("price.change_24h", "24h price change", main["change_24h_pct"], unit="pct", source=pool_source, endpoint=endpoint, as_of=as_of, url=url, replace=True)
            facts.change_24h_pct = main["change_24h_pct"]

        # --- reconciliation -------------------------------------------------
        effective, key, inconsistent = reconcile_reserve(facts.total_reserve_provider_usd, reserve)
        facts.liquidity_usd = effective
        facts.liquidity_key = key
        facts.reserve_inconsistent = inconsistent
        if inconsistent:
            steps.append(
                Step(
                    "pools.consistency",
                    "degraded",
                    "the token endpoint's total reserve is below the deepest pool's reserve; "
                    "the pool figure is used and the disagreement is listed as a data gap",
                    pool_source,
                )
            )
        if main_volume is not None and reserve is not None:
            facts.dex_volume_24h_usd = main_volume
            facts.dex_liquidity_usd = reserve
            facts.dex_turnover_ratio = turnover_ratio(main_volume, reserve)

    # ------------------------------------------------------------------ #
    def _supply(self, mint: str, ledger: EvidenceLedger, steps: list[Step], facts: Facts) -> None:
        now = now_iso(self.clock)
        try:
            info, meta = self.solana.get_mint_info(mint)
        except (RateLimited, RpcError) as exc:
            steps.append(Step("solana.mint", "degraded", f"mint account read failed: {type(exc).__name__}", "Solana RPC"))
            for key, label, unit in (
                ("mint.authority", "Mint authority", "authority"),
                ("mint.freeze_authority", "Freeze authority", "authority"),
                ("supply.tokens", "Supply", "token_amount"),
                ("supply.decimals", "Decimals", "int"),
            ):
                self._mark(ledger, key, label, None, unit, "Solana RPC", "getAccountInfo", now, reason=type(exc).__name__)
            return

        if info is None:
            steps.append(Step("solana.mint", "degraded", "mint account not found on this cluster", "Solana RPC"))
            for key, label, unit in (
                ("mint.authority", "Mint authority", "authority"),
                ("mint.freeze_authority", "Freeze authority", "authority"),
                ("supply.tokens", "Supply", "token_amount"),
                ("supply.decimals", "Decimals", "int"),
            ):
                self._mark(ledger, key, label, None, unit, "Solana RPC", "getAccountInfo", now, reason="account not found")
            return

        as_of = meta.get("as_of", now)
        ledger.add("mint.authority", "Mint authority", bool(info.mint_authority), unit="authority", source="Solana RPC", endpoint="getAccountInfo", as_of=as_of, url=self.settings.solana_rpc_url)
        ledger.add("mint.freeze_authority", "Freeze authority", bool(info.freeze_authority), unit="authority", source="Solana RPC", endpoint="getAccountInfo", as_of=as_of, url=self.settings.solana_rpc_url)
        facts.mint_authority_active = bool(info.mint_authority)
        facts.freeze_authority_active = bool(info.freeze_authority)
        if info.supply_tokens is not None:
            ledger.add("supply.tokens", "Supply", info.supply_tokens, unit="token_amount", source="Solana RPC", endpoint="getAccountInfo", as_of=as_of, url=self.settings.solana_rpc_url)
        else:
            self._mark(ledger, "supply.tokens", "Supply", None, "token_amount", "Solana RPC", "getAccountInfo", as_of, reason="mint account carried no supply")
        if info.decimals is not None:
            ledger.add("supply.decimals", "Decimals", info.decimals, unit="int", source="Solana RPC", endpoint="getAccountInfo", as_of=as_of, url=self.settings.solana_rpc_url)
        else:
            self._mark(ledger, "supply.decimals", "Decimals", None, "int", "Solana RPC", "getAccountInfo", as_of, reason="mint account carried no decimals")
        steps.append(
            Step(
                "solana.mint",
                "ok",
                "mint and freeze authority read at slot " + str(meta.get("slot") or "?"),
                "Solana RPC",
            )
        )
        try:
            supply, _ = self.solana.get_token_supply(mint)
            if supply and supply.ui_amount is not None and info.supply_tokens is not None:
                drift = abs(supply.ui_amount - info.supply_tokens) / max(info.supply_tokens, 1e-12)
                if drift > 0.005:
                    steps.append(Step("solana.supply", "degraded", f"getTokenSupply differs from account supply by {drift:.2%}", "Solana RPC"))
                else:
                    steps.append(Step("solana.supply", "ok", "getTokenSupply agrees with the mint account", "Solana RPC"))
        except (RateLimited, RpcError) as exc:
            steps.append(Step("solana.supply", "degraded", f"supply cross-check skipped: {type(exc).__name__}", "Solana RPC"))

    # ------------------------------------------------------------------ #
    def _holders(self, mint: str, ledger: EvidenceLedger, steps: list[Step], facts: Facts) -> None:
        now = now_iso(self.clock)
        try:
            rows, meta = self.solana.get_largest_accounts(mint)
        except (RateLimited, RpcError) as exc:
            steps.append(Step("solana.holders", "degraded", f"largest-account read failed: {type(exc).__name__}", "Solana RPC"))
            self._mark(ledger, "holders.top10_share", "Top-10 token accounts", None, "pct_plain", "Solana RPC", "getTokenLargestAccounts", now, reason=type(exc).__name__)
            return
        supply = ledger.value_of("supply.tokens")
        amounts = [row["ui_amount"] for row in rows if row.get("ui_amount")]
        if not rows or not supply:
            steps.append(Step("solana.holders", "degraded", "no holder rows or no supply to compare against", "Solana RPC"))
            self._mark(ledger, "holders.top10_share", "Top-10 token accounts", None, "pct_plain", "Solana RPC", "getTokenLargestAccounts", now, reason="not enough data")
            return
        top = sum(amounts[:10])
        share = min(100.0, top / supply * 100.0)
        ledger.add(
            "holders.top10_share",
            "Top-10 token accounts",
            round(share, 2),
            unit="pct_plain",
            source="Solana RPC",
            endpoint="getTokenLargestAccounts",
            as_of=meta.get("as_of", now),
            url=self.settings.solana_rpc_url,
            missing_reason="",
        )
        ledger.add("holders.top10_accounts", "Token accounts read", len(rows), unit="int", source="Solana RPC", endpoint="getTokenLargestAccounts", as_of=meta.get("as_of", now), url=self.settings.solana_rpc_url)
        facts.top10_share_pct = round(share, 2)
        steps.append(Step("solana.holders", "ok", f"top-10 of {len(rows)} token accounts summed", "Solana RPC"))

    # ------------------------------------------------------------------ #
    def _derived(self, ledger: EvidenceLedger, steps: list[Step], generated_at: str) -> None:
        """Fill FDV from price × supply when no provider reported it, and say so."""
        price = ledger.value_of("price.usd")
        supply = ledger.value_of("supply.tokens")
        if not price or not supply or ledger.value_of("market.fdv_usd") is not None:
            return
        ledger.add(
            "market.fdv_usd",
            "Fully diluted valuation",
            float(price) * float(supply),
            unit="usd_compact",
            source="Sentinel (computed)",
            endpoint="price × supply",
            as_of=generated_at,
            replace=True,
        )
        steps.append(Step("derived.market", "ok", "FDV computed as price × supply (no provider reported one)", "Sentinel"))

    # ------------------------------------------------------------------ #
    def _ensure_identity(self, ledger: EvidenceLedger, token: dict[str, Any], source: str, meta) -> None:
        """Name and ticker can come from the onchain source when Coingecko has no coin record."""
        if ledger.get("resolve.name") is None and token.get("name"):
            ledger.add(
                "resolve.name",
                "Token name",
                token["name"],
                source=source,
                endpoint=meta.endpoint,
                as_of=meta.as_of,
                url=meta.url,
            )
        if ledger.get("resolve.symbol") is None and token.get("symbol"):
            ledger.add(
                "resolve.symbol",
                "Ticker",
                str(token["symbol"]).upper(),
                source=source,
                endpoint=meta.endpoint,
                as_of=meta.as_of,
                url=meta.url,
            )

    # ------------------------------------------------------------------ #
    def _mark(
        self,
        ledger: EvidenceLedger,
        key: str,
        label: str,
        value: Any,
        unit: str,
        source: str,
        endpoint: str,
        generated_at: str,
        reason: str,
        url: str = "",
    ) -> str:
        if ledger.get(key) is not None:
            return ledger.get(key).id  # type: ignore[union-attr]
        return ledger.mark_missing(key, label, source=source, endpoint=endpoint, as_of=generated_at, reason=reason, url=url)

    # ------------------------------------------------------------------ #
    def brief(self, mints: Iterable[str], limit: int = 10) -> list[Report]:
        reports = [self.scan(mint) for mint in list(mints)[:limit]]
        return sorted(reports, key=lambda r: (-r.score, r.symbol))
