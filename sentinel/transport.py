"""HTTP plumbing: one small Transport interface, three implementations.

* ``RequestsTransport`` - live network, retries on 429/5xx, honours Retry-After.
* ``FixtureTransport``  - replays recorded responses (offline demo and tests).
* ``RecordingTransport``- wraps another transport and writes what it saw.

A caller may pass a ``RetryPolicy`` for one logical request.  That exists
because the two kinds of upstream answer to a 429 differently: a REST API
throttles per minute and its ``Retry-After`` is worth obeying, while the public
Solana RPC throttles *per method* and retrying the same method four times just
spends half a minute to fail again.

Everything above this layer talks to a ``Transport`` and never to a socket, so
the whole agent can be exercised offline and deterministically.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol

from .errors import FixtureMissing, HttpError, PlanNotAllowed, RateLimited

JSON = Any


@dataclass(frozen=True)
class RetryPolicy:
    """Per-request retry settings.  ``None`` keeps the transport's own setting."""

    retries: int | None = None
    retry_429: bool = True
    retry_after_cap: float = 60.0


DEFAULT_RETRY_POLICY = RetryPolicy()

#: A JSON-RPC 429 is per *method* ("Too many requests for a specific RPC call")
#: and does not clear by waiting, so the call is made once and the run records
#: ``unavailable (RateLimited)`` instead of sleeping out the Retry-After.
JSON_RPC_RETRY_POLICY = RetryPolicy(retry_429=False, retry_after_cap=2.0)


def normalize_url(url: str) -> str:
    """Compare URLs by scheme/host/path and *unordered* query parameters."""
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query.sort()
    return urllib.parse.urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urllib.parse.urlencode(query), "")
    )


@dataclass
class HttpResponse:
    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)
    url: str = ""

    def json(self) -> JSON:
        if not self.body:
            return None
        return json.loads(self.body.decode("utf-8"))

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class Transport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        json_body: JSON | None = None,
        policy: RetryPolicy | None = None,
    ) -> HttpResponse:
        ...


# --------------------------------------------------------------------------- #
# Live transport
# --------------------------------------------------------------------------- #
class _UrllibSession:
    def request(self, method: str, url: str, headers: Mapping[str, str], data: bytes | None) -> tuple[int, bytes, Mapping[str, str]]:
        req = urllib.request.Request(url, data=data, method=method, headers=dict(headers))
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed https hosts
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:  # 4xx/5xx are normal answers here
            return exc.code, exc.read(), dict(exc.headers or {})


class _RequestsSession:
    def __init__(self) -> None:
        import requests  # noqa: PLC0415 - optional dependency

        self._requests = requests
        self._session = requests.Session()

    def request(self, method: str, url: str, headers: Mapping[str, str], data: bytes | None) -> tuple[int, bytes, Mapping[str, str]]:
        resp = self._session.request(method, url, headers=dict(headers), data=data, timeout=30)
        return resp.status_code, resp.content, dict(resp.headers)


class RequestsTransport:
    """Live HTTP with bounded retries.  Sleep is injectable so tests stay fast."""

    RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

    def __init__(
        self,
        retries: int = 3,
        backoff: float = 1.5,
        sleep: Callable[[float], None] = time.sleep,
        session: Any | None = None,
    ) -> None:
        self.retries = retries
        self.backoff = backoff
        self._sleep = sleep
        self.session = session or self._default_session()

    @staticmethod
    def _default_session() -> Any:
        try:
            return _RequestsSession()
        except Exception:  # requests is optional
            return _UrllibSession()

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        json_body: JSON | None = None,
        policy: RetryPolicy | None = None,
    ) -> HttpResponse:
        policy = policy or DEFAULT_RETRY_POLICY
        retries = self.retries if policy.retries is None else policy.retries
        data = None
        hdrs = dict(headers)
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        last: HttpResponse | None = None
        for attempt in range(retries + 1):
            status, body, resp_headers = self.session.request(method, url, hdrs, data)
            last = HttpResponse(status=status, body=body, headers=resp_headers, url=url)
            if status not in self.RETRY_STATUS:
                return last
            if status == 429 and not policy.retry_429:
                break
            if attempt == retries:
                break
            wait = self._retry_after(resp_headers) or (self.backoff * (2**attempt))
            self._sleep(min(wait, policy.retry_after_cap))
        assert last is not None
        if last.status == 429:
            raise RateLimited(last.status, url, last.text[:300])
        raise HttpError(last.status, url, last.text[:300])

    @staticmethod
    def _retry_after(headers: Mapping[str, str]) -> float | None:
        for key, value in headers.items():
            if key.lower() == "retry-after":
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return None
        return None


# --------------------------------------------------------------------------- #
# Fixture transport (offline replay)
# --------------------------------------------------------------------------- #
class FixtureTransport:
    """Replays a recorded scenario file.

    Scenario shape::

        {"name": "...", "recorded_at": "...", "mints": ["..."], "responses": [
            {"method": "GET", "url": "https://...", "status": 200, "body": {...}},
            {"method": "POST", "url": "https://...", "request": {...}, "status": 429, "body": {...}}
        ]}

    JSON-RPC requests all share one URL, so a recorded request body is matched
    on ``method`` and ``params`` (the JSON-RPC ``id`` is ignored).
    """

    def __init__(self, responses: list[dict], name: str = "scenario") -> None:
        self.name = name
        self.recorded_at: str | None = None
        self._exact: dict[tuple[str, str, str | None], dict] = {}
        self._by_url: dict[tuple[str, str], list[dict]] = {}
        for item in responses:
            method = item.get("method", "GET").upper()
            url = normalize_url(item["url"])
            self._exact[(method, url, _body_key(item.get("request")))] = item
            self._by_url.setdefault((method, url), []).append(item)
        self.calls: list[tuple[str, str]] = []

    @classmethod
    def from_file(cls, path: str) -> "FixtureTransport":
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        transport = cls(data.get("responses", []), name=data.get("name", os.path.basename(path)))
        transport.recorded_at = data.get("recorded_at")
        return transport

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        json_body: JSON | None = None,
        policy: RetryPolicy | None = None,  # noqa: ARG002 - replay has nothing to retry
    ) -> HttpResponse:
        method = method.upper()
        normalized = normalize_url(url)
        self.calls.append((method, normalized))
        item = self._exact.get((method, normalized, _body_key(json_body)))
        if item is None:
            candidates = self._by_url.get((method, normalized), [])
            if len(candidates) == 1:
                item = candidates[0]
            else:
                seen = ", ".join(sorted({str(c.get("request", {}).get("method") if isinstance(c.get("request"), dict) else "-") for c in candidates})) or "none"
                raise FixtureMissing(
                    f"No recorded response for {method} {url} in scenario '{self.name}' "
                    f"({len(candidates)} candidate(s) for this URL; recorded request kinds: {seen})"
                )
        body = item.get("body")
        raw = b"" if body is None else json.dumps(body).encode("utf-8")
        return HttpResponse(status=item.get("status", 200), body=raw, headers=item.get("headers", {}), url=url)


class RecordingTransport:
    """Wraps a transport and stores every exchange so a run can be replayed."""

    def __init__(self, inner: Transport, path: str, name: str = "recorded") -> None:
        self.inner = inner
        self.path = path
        self.name = name
        self.responses: list[dict] = []
        self.recorded_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        json_body: JSON | None = None,
        policy: RetryPolicy | None = None,
    ) -> HttpResponse:
        try:
            resp = self.inner.request(method, url, headers, json_body, policy=policy)
        except HttpError as exc:  # keep error answers replayable too
            error_entry = {"method": method.upper(), "url": url, "status": exc.status, "body": _safe_json(exc.body)}
            if json_body is not None:
                error_entry["request"] = json_body
            self.responses.append(error_entry)
            self.flush()
            raise
        entry = {"method": method.upper(), "url": url, "status": resp.status, "body": _safe_json(resp.text)}
        if json_body is not None:
            entry["request"] = json_body
        self.responses.append(entry)
        self.flush()
        return resp

    def flush(self) -> None:
        payload = {"name": self.name, "recorded_at": self.recorded_at, "responses": self.responses}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)


def _safe_json(text: str) -> JSON:
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text[:2000]


def _body_key(body: JSON | None) -> str | None:
    """Identity of a request body, ignoring the volatile JSON-RPC id."""
    if body is None:
        return None
    if isinstance(body, dict) and body.get("jsonrpc") == "2.0":
        return json.dumps({"method": body.get("method"), "params": body.get("params")}, sort_keys=True)
    return json.dumps(body, sort_keys=True)


def classify_error(resp: HttpResponse) -> None:
    """Turn a non-2xx provider answer into the right exception type."""
    if resp.status == 404:
        from .errors import NotFound  # local import keeps the module graph flat

        raise NotFound(resp.status, resp.url, resp.text[:300])
    if resp.status in (401, 403):
        raise PlanNotAllowed(resp.status, resp.url, resp.text[:300])
    if resp.status == 429:
        raise RateLimited(resp.status, resp.url, resp.text[:300])
    if resp.status >= 400:
        raise HttpError(resp.status, resp.url, resp.text[:300])
