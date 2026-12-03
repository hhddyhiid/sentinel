"""Error types used across the data sources.

The distinction matters for the agent: a *plan* error means the endpoint exists
but the current API key may not call it (Coingecko answers 401/403 with an
error_code), while a *rate limit* is temporary and worth retrying, and a
*not found* means the token simply is not indexed.  The agent degrades on the
first two and treats the last as a normal data point ("unlisted on Coingecko").
"""

from __future__ import annotations


class SentinelError(Exception):
    """Base class for every error this package raises on purpose."""


class HttpError(SentinelError):
    def __init__(self, status: int, url: str, body: str = "") -> None:
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url
        self.body = body


class RateLimited(HttpError):
    """429 (or a provider-specific throttle response)."""


class PlanNotAllowed(HttpError):
    """The endpoint needs a paid/keyed plan this client does not have."""


class NotFound(HttpError):
    """404 - the resource is not indexed by the provider."""


class RpcError(SentinelError):
    """A JSON-RPC error object came back from the Solana node."""

    def __init__(self, code: int, message: str, method: str) -> None:
        super().__init__(f"JSON-RPC {code} on {method}: {message}")
        self.code = code
        self.message = message
        self.method = method


class FixtureMissing(SentinelError):
    """Replay mode asked for a request that was never recorded."""


class ProviderUnavailable(SentinelError):
    """Every provider for a given fact failed; the fact is left unknown."""
