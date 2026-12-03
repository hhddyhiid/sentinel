from __future__ import annotations

import json
import os
import tempfile
import unittest

from sentinel.errors import FixtureMissing, HttpError, RateLimited
from sentinel.transport import (
    FixtureTransport,
    RecordingTransport,
    RequestsTransport,
    normalize_url,
)
from tests.support import FakeSession, json_response, rpc


class TestNormalizeUrl(unittest.TestCase):
    def test_query_order_does_not_matter(self):
        a = normalize_url("https://api.coingecko.com/api/v3/coins/bonk?days=7&vs_currency=usd")
        b = normalize_url("https://api.coingecko.com/api/v3/coins/bonk?vs_currency=usd&days=7")
        self.assertEqual(a, b)

    def test_host_case_and_fragment_ignored(self):
        self.assertEqual(
            normalize_url("HTTPS://API.Example.COM/x#frag"),
            normalize_url("https://api.example.com/x"),
        )


class TestRequestsTransport(unittest.TestCase):
    def test_retries_a_throttled_call_then_succeeds(self):
        sleeps: list[float] = []
        session = FakeSession([json_response({"throttled": True}, 429), json_response({"ok": True})])
        transport = RequestsTransport(retries=1, backoff=2.0, sleep=sleeps.append, session=session)
        resp = transport.request("GET", "https://x.test/a", {})
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.json(), {"ok": True})
        self.assertEqual(sleeps, [2.0])

    def test_honours_retry_after_header(self):
        sleeps: list[float] = []
        session = FakeSession([json_response({}, 429, {"Retry-After": "7"}), json_response({"ok": True})])
        transport = RequestsTransport(retries=1, backoff=2.0, sleep=sleeps.append, session=session)
        transport.request("GET", "https://x.test/a", {})
        self.assertEqual(sleeps, [7.0])

    def test_exhausted_retries_raise_rate_limited(self):
        session = FakeSession([json_response({}, 429), json_response({}, 429)])
        transport = RequestsTransport(retries=1, backoff=0.0, sleep=lambda _: None, session=session)
        with self.assertRaises(RateLimited):
            transport.request("GET", "https://x.test/a", {})

    def test_server_error_becomes_http_error(self):
        session = FakeSession([json_response({"boom": True}, 503)])
        transport = RequestsTransport(retries=0, sleep=lambda _: None, session=session)
        with self.assertRaises(HttpError) as ctx:
            transport.request("GET", "https://x.test/a", {})
        self.assertEqual(ctx.exception.status, 503)


class TestFixtureTransport(unittest.TestCase):
    def test_matches_either_query_order(self):
        fixture = FixtureTransport([{"method": "GET", "url": "https://x.test/a?b=2&a=1", "status": 200, "body": {"v": 1}}])
        resp = fixture.request("GET", "https://x.test/a?a=1&b=2", {})
        self.assertEqual(resp.json(), {"v": 1})

    def test_json_rpc_is_matched_on_method_and_params(self):
        fixture = FixtureTransport(
            [
                rpc("getAccountInfo", ["MINT", {"encoding": "jsonParsed"}], result={"value": {"a": 1}}),
                rpc("getTokenSupply", ["MINT"], result={"value": {"amount": "1"}}),
            ]
        )
        first = fixture.request(
            "POST", "https://rpc.test", {}, {"jsonrpc": "2.0", "id": 99, "method": "getTokenSupply", "params": ["MINT"]}
        )
        self.assertEqual(first.json()["result"], {"value": {"amount": "1"}})

    def test_replays_error_answers(self):
        fixture = FixtureTransport([rpc("getTokenLargestAccounts", ["MINT"], result=None, error={"code": 429, "message": "Too many requests"})])
        resp = fixture.request(
            "POST", "https://rpc.test", {}, {"jsonrpc": "2.0", "id": 1, "method": "getTokenLargestAccounts", "params": ["MINT"]}
        )
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.json()["error"]["code"], 429)

    def test_missing_request_names_what_was_recorded(self):
        fixture = FixtureTransport(
            [rpc("getTokenSupply", ["MINT"], result={}), rpc("getAccountInfo", ["MINT"], result={"value": None})]
        )
        with self.assertRaises(FixtureMissing) as ctx:
            fixture.request("POST", "https://rpc.test", {}, {"jsonrpc": "2.0", "id": 1, "method": "getHealth", "params": []})
        self.assertIn("getTokenSupply", str(ctx.exception))

    def test_loads_from_file(self):
        payload = {"name": "demo", "responses": [{"method": "GET", "url": "https://x.test/a", "status": 200, "body": {"v": 2}}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            fixture = FixtureTransport.from_file(path)
            self.assertEqual(fixture.name, "demo")
            self.assertEqual(fixture.request("GET", "https://x.test/a", {}).json(), {"v": 2})


class TestRecordingTransport(unittest.TestCase):
    def test_records_requests_and_errors(self):
        class Session:
            def request(self, method, url, headers, data):
                return 200, b'{"ok": true}', {}

        inner = RequestsTransport(retries=0, sleep=lambda _: None, session=Session())
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.json")
            recorder = RecordingTransport(inner, path, name="rec")
            recorder.request("POST", "https://rpc.test", {}, {"jsonrpc": "2.0", "id": 1, "method": "getHealth", "params": []})
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["name"], "rec")
            self.assertEqual(data["responses"][0]["request"]["method"], "getHealth")
            self.assertEqual(data["responses"][0]["status"], 200)


if __name__ == "__main__":
    unittest.main()
