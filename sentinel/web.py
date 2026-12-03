"""A one-command, read-only web demo: ``python3 -m sentinel serve``.

Design constraints, because this is a demo and not a product service:

* read-only - only GET/HEAD are implemented, and nothing is stored server side;
* no secrets - the page never renders the API key, and the JSON output strips it;
* offline by default - the recorded scenario answers, so a judge with no key sees
  the whole pipeline in one second;
* the same code path as the CLI - the page is a view over ``DueDiligenceAgent``,
  not a second implementation.
"""

from __future__ import annotations

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .agent import DueDiligenceAgent
from .config import Settings
from .errors import FixtureMissing
from .html import render_error, render_landing, render_offline_miss, render_report
from .sources.coingecko import CoingeckoClient
from .sources.geckoterminal import GeckoTerminalClient
from .sources.solana import SolanaRpcClient
from .transport import FixtureTransport, RequestsTransport

MINT_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


def build_agent(settings: Settings, transport) -> DueDiligenceAgent:
    return DueDiligenceAgent(
        settings=settings,
        coingecko=CoingeckoClient(transport, settings),
        geckoterminal=GeckoTerminalClient(transport, settings),
        solana=SolanaRpcClient(transport, settings),
    )


class DemoApp:
    """Holds the scenario and answers scans for the handler."""

    def __init__(self, fixtures: str, allow_live: bool = False) -> None:
        self.fixtures = fixtures
        self.allow_live = allow_live
        self.settings = Settings.from_env()
        self._fixture = FixtureTransport.from_file(fixtures)
        self.examples = self._load_examples()

    def _load_examples(self) -> list:
        try:
            with open(self.fixtures, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return []
        reports = []
        agent = build_agent(self.settings, self._fixture)
        for mint in data.get("mints", [])[:4]:
            try:
                reports.append(agent.scan(mint))
            except Exception:  # noqa: BLE001 - an example is optional
                continue
        return reports

    def scan(self, mint: str, mode: str):
        if mode == "live":
            if not self.allow_live:
                raise PermissionError("live scans are disabled on this server; start it with --allow-live to enable them")
            settings = Settings.from_env()
            return build_agent(settings, RequestsTransport(retries=settings.http_retries, backoff=settings.http_backoff)).scan(mint)
        return build_agent(self.settings, self._fixture).scan(mint)


class SentinelHandler(BaseHTTPRequestHandler):
    server_version = "SentinelDemo/2.0"
    sys_version = ""
    app: DemoApp  # set by the server factory

    # ------------------------------------------------------------------ #
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self._handle(body=True)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(body=False)

    def do_POST(self) -> None:  # noqa: N802
        self._send(405, b"only GET is supported: this demo is read-only\n", "text/plain; charset=utf-8")
        self.close_connection = True

    # ------------------------------------------------------------------ #
    def _handle(self, body: bool) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        try:
            if path == "/":
                self._send(200, self._landing().encode("utf-8"), "text/html; charset=utf-8", body=body)
            elif path == "/health":
                self._send(200, json.dumps({"status": "ok", "mode": "live" if self.app.allow_live else "recorded"}).encode(), "application/json", body=body)
            elif path in ("/scan", "/scan.json"):
                self._scan(query, as_json=path.endswith(".json"), body=body)
            elif path == "/robots.txt":
                self._send(200, b"User-agent: *\nDisallow: /\n", "text/plain; charset=utf-8", body=body)
            else:
                self._send(404, render_error("No such page.").encode("utf-8"), "text/html; charset=utf-8", body=body)
        except Exception as exc:  # noqa: BLE001 - a demo must answer with a page, not a traceback
            self._send(500, render_error("The scan failed before it could produce a memo.", f"{type(exc).__name__}").encode("utf-8"), "text/html; charset=utf-8", body=body)

    def _landing(self) -> str:
        return render_landing(self.app.examples, os.path.basename(self.app.fixtures), self.app.allow_live)

    def _scan(self, query: dict, as_json: bool, body: bool) -> None:
        mint = (query.get("mint") or [""])[0].strip()
        mode = (query.get("mode") or ["demo"])[0].strip().lower()
        if mode not in ("demo", "live"):
            mode = "demo"
        if not mint:
            self._send(400, render_error("A mint address is required.", "").encode("utf-8"), "text/html; charset=utf-8", body=body)
            return
        if len(mint) > 64 or not MINT_RE.match(mint):
            self._send(400, render_error("That does not look like a Solana mint address.", "expected 32-44 base58 characters").encode("utf-8"), "text/html; charset=utf-8", body=body)
            return
        try:
            report = self.app.scan(mint, mode)
        except PermissionError as exc:
            self._send(403, render_error(str(exc)).encode("utf-8"), "text/html; charset=utf-8", body=body)
            return
        except FixtureMissing as exc:
            if as_json:
                self._send(502, json.dumps({"error": "FixtureMissing", "detail": str(exc)[:300]}).encode(), "application/json", body=body)
            else:
                self._send(
                    404,
                    render_offline_miss(self.app.examples, os.path.basename(self.app.fixtures), mint).encode("utf-8"),
                    "text/html; charset=utf-8",
                    body=body,
                )
            return
        except Exception as exc:  # noqa: BLE001
            if as_json:
                self._send(502, json.dumps({"error": type(exc).__name__, "detail": str(exc)[:300]}).encode(), "application/json", body=body)
            else:
                self._send(500, render_error("The scan failed before it could produce a memo.", f"{type(exc).__name__}").encode("utf-8"), "text/html; charset=utf-8", body=body)
            return
        if as_json:
            self._send(200, json.dumps(report.as_dict(), indent=2, ensure_ascii=False).encode("utf-8"), "application/json", body=body)
        else:
            self._send(200, render_report(report, mode).encode("utf-8"), "text/html; charset=utf-8", body=body)

    # ------------------------------------------------------------------ #
    def _send(self, status: int, payload: bytes, content_type: str, body: bool = True) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(payload)

    def log_message(self, fmt: str, *args) -> None:  # keep the console readable
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def make_server(host: str, port: int, fixtures: str, allow_live: bool = False) -> ThreadingHTTPServer:
    app = DemoApp(fixtures, allow_live=allow_live)
    handler = type("BoundSentinelHandler", (SentinelHandler,), {"app": app})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    return httpd


def serve(host: str, port: int, fixtures: str, allow_live: bool = False) -> int:
    httpd = make_server(host, port, fixtures, allow_live=allow_live)
    shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
    print(f"Sentinel demo on http://{shown}:{port}/  (scenario: {os.path.basename(fixtures)}, live={'on' if allow_live else 'off'})")
    print("GET only, nothing stored; Ctrl-C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


__all__ = ["make_server", "serve", "DemoApp", "MINT_RE"]
