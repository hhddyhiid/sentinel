"""Runtime settings and the risk thresholds the rules use.

Thresholds are deliberately explicit and overridable from the environment so a
judge can tighten or loosen them without touching code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, float(default)))


@dataclass(frozen=True)
class Thresholds:
    """Cut-offs behind every risk rule (all in USD / percent / hours)."""

    min_liquidity_usd: float = 50_000.0
    thin_liquidity_hard_floor_usd: float = 5_000.0
    max_top10_pct: float = 60.0
    price_drop_24h_pct: float = 20.0
    price_drop_7d_pct: float = 40.0
    young_pool_hours: float = 24.0
    churn_ratio: float = 10.0
    sell_pressure_ratio: float = 1.5
    min_unique_traders_24h: int = 10

    @classmethod
    def from_env(cls) -> "Thresholds":
        return cls(
            min_liquidity_usd=_env_float("SENTINEL_MIN_LIQUIDITY_USD", cls.min_liquidity_usd),
            thin_liquidity_hard_floor_usd=_env_float("SENTINEL_HARD_FLOOR_USD", cls.thin_liquidity_hard_floor_usd),
            max_top10_pct=_env_float("SENTINEL_MAX_TOP10_PCT", cls.max_top10_pct),
            price_drop_24h_pct=_env_float("SENTINEL_DROP_24H_PCT", cls.price_drop_24h_pct),
            price_drop_7d_pct=_env_float("SENTINEL_DROP_7D_PCT", cls.price_drop_7d_pct),
            young_pool_hours=_env_float("SENTINEL_YOUNG_POOL_HOURS", cls.young_pool_hours),
            churn_ratio=_env_float("SENTINEL_CHURN_RATIO", cls.churn_ratio),
            sell_pressure_ratio=_env_float("SENTINEL_SELL_RATIO", cls.sell_pressure_ratio),
            min_unique_traders_24h=_env_int("SENTINEL_MIN_TRADERS_24H", cls.min_unique_traders_24h),
        )


@dataclass(frozen=True)
class Settings:
    coingecko_api_key: str = ""
    coingecko_plan: str = "demo"          # "demo" | "pro" | "public"
    coingecko_base_url: str = "https://api.coingecko.com/api/v3"
    geckoterminal_base_url: str = "https://api.geckoterminal.com/api/v2"
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    network: str = "solana"
    http_retries: int = 3
    http_backoff: float = 1.5
    thresholds: Thresholds = field(default_factory=Thresholds)

    @classmethod
    def from_env(cls) -> "Settings":
        plan = (os.environ.get("COINGECKO_PLAN") or ("demo" if os.environ.get("COINGECKO_API_KEY") else "public")).strip()
        base = os.environ.get("COINGECKO_BASE_URL")
        if not base:
            base = "https://pro-api.coingecko.com/api/v3" if plan == "pro" else "https://api.coingecko.com/api/v3"
        return cls(
            coingecko_api_key=os.environ.get("COINGECKO_API_KEY", "").strip(),
            coingecko_plan=plan,
            coingecko_base_url=base.rstrip("/"),
            geckoterminal_base_url=(os.environ.get("GECKOTERMINAL_BASE_URL") or cls.geckoterminal_base_url).rstrip("/"),
            solana_rpc_url=(os.environ.get("SOLANA_RPC_URL") or cls.solana_rpc_url).strip(),
            network=os.environ.get("SENTINEL_NETWORK", "solana").strip(),
            http_retries=_env_int("SENTINEL_HTTP_RETRIES", cls.http_retries),
            http_backoff=_env_float("SENTINEL_HTTP_BACKOFF", cls.http_backoff),
            thresholds=Thresholds.from_env(),
        )

    def coingecko_auth_headers(self) -> dict[str, str]:
        """Coingecko uses a different header per plan.  Never log this dict."""
        headers = {"Accept": "application/json"}
        if not self.coingecko_api_key:
            return headers
        if self.coingecko_plan == "pro":
            headers["x-cg-pro-api-key"] = self.coingecko_api_key
        else:
            headers["x-cg-demo-api-key"] = self.coingecko_api_key
        return headers

    def redacted(self) -> dict[str, object]:
        """Settings for logs / `doctor`, with the API key reduced to its presence."""
        out = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "coingecko_api_key":
                out[f.name] = "set" if value else "not set"
            elif f.name == "thresholds":
                out[f.name] = getattr(value, "__dict__", str(value))
            else:
                out[f.name] = value
        return out
