from __future__ import annotations

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from sentinel.cli import _check_coingecko, _check_solana, _emit_report, main
from sentinel.evidence import EvidenceLedger
from tests.support import resp, rpc, settings, transport

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "fixtures", "demo-long-tail.json")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
PQC = "GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump"


@unittest.skipUnless(os.path.exists(DEMO), "demo fixture not recorded")
class TestCli(unittest.TestCase):
    def test_scan_writes_a_memo(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "memo.md")
            code = main(["scan", "--mint", BONK, "--fixtures", DEMO, "--out", out, "--quiet"])
            self.assertEqual(code, 0)
            with open(out, "r", encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("due diligence", text)
            self.assertIn("[E", text)

    def test_scan_json_is_machine_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "report.json")
            code = main(["scan", "--mint", PQC, "--fixtures", DEMO, "--json", "--out", out])
            self.assertEqual(code, 0)
            with open(out, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["mint"], PQC)
            self.assertIn(data["grade"], {"A", "B", "C", "D", "F"})

    def test_brief_ranks_several_mints(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "brief.md")
            code = main(["brief", "--mint", BONK, "--mint", PQC, "--fixtures", DEMO, "--out", out])
            self.assertEqual(code, 0)
            with open(out, "r", encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("Long-tail Solana scan", text)
            self.assertIn("PQC", text)
            self.assertIn("BONK", text)

    def test_brief_without_mints_is_a_usage_error(self):
        self.assertEqual(main(["brief", "--fixtures", DEMO]), 2)

    def test_demo_command_writes_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main(["demo", "--out-dir", tmp])
            self.assertEqual(code, 0)
            names = sorted(os.listdir(tmp))
            self.assertIn("brief.md", names)
            self.assertEqual(len(names), 3)

    def test_doctor_in_offline_mode(self):
        self.assertEqual(main(["doctor", "--fixtures", DEMO]), 0)

    def test_scout_uses_the_newest_pools(self):
        from tests.support import gt_pools_payload, gt_token_payload, largest_accounts_payload, mint_account_payload, resp, rpc

        mint = "ScoutMint111111111111111111111111111111111111"
        responses = [
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{mint}", "status": 404, "body": {"error": "coin not found"}},
            {
                "method": "GET",
                "url": "https://api.geckoterminal.com/api/v2/networks/solana/new_pools?page=1",
                "status": 200,
                "body": {
                    "data": [
                        {
                            "id": "solana_POOLNEW",
                            "type": "pool",
                            "attributes": {"address": "POOLNEW", "name": "NEW / SOL", "reserve_in_usd": "1200", "pool_created_at": "2026-12-03T04:47:30Z"},
                            "relationships": {"base_token": {"data": {"id": f"solana_{mint}"}}},
                        }
                    ]
                },
            },
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{mint}", "status": 401, "body": {"status": {"error_code": 401}}},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}", "status": 200, "body": gt_token_payload(mint, name="New Thing", symbol="NEW", reserve=1200.0)},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}/pools?page=1", "status": 200, "body": gt_pools_payload(mint, reserve=1200.0)},
            rpc("getAccountInfo", [mint, {"encoding": "jsonParsed"}], result=mint_account_payload(mint)),
            rpc("getTokenSupply", [mint], result={"context": {"slot": 1}, "value": {"amount": "1000000000000000", "decimals": 6, "uiAmount": 1e9}}),
            rpc("getTokenLargestAccounts", [mint], result=largest_accounts_payload([5_000_000.0], decimals=6)),
        ]
        for entry in responses:  # the CLI resolves Settings.from_env(), whose RPC host is the public one
            if entry["method"] == "POST":
                entry["url"] = "https://api.mainnet-beta.solana.com"
        with tempfile.TemporaryDirectory() as tmp:
            scenario = os.path.join(tmp, "scout.json")
            with open(scenario, "w", encoding="utf-8") as fh:
                json.dump({"name": "scout", "responses": responses}, fh)
            out = os.path.join(tmp, "scout.md")
            code = main(["scout", "--limit", "1", "--fixtures", scenario, "--out", out])
            self.assertEqual(code, 0)
            with open(out, "r", encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("NEW", text)
            self.assertIn("Long-tail Solana scan", text)

    def test_doctor_accepts_a_healthy_node_that_answers_ok(self):
        """S-P0-2: doctor used to crash on the healthy answer."""
        check = _check_solana(settings(), transport([rpc("getHealth", [], result="ok")]))
        self.assertEqual(check["status"], "ok")
        self.assertIn("getHealth", check["detail"])

    def test_doctor_calls_a_public_rate_limit_normal(self):
        check = _check_coingecko(
            settings(),
            transport([{"method": "GET", "url": "https://api.coingecko.com/api/v3/ping", **resp(429, {"status": {"error_code": 429}})}]),
        )
        self.assertEqual(check["status"], "degraded")
        self.assertIn("429", check["detail"])
        self.assertIn("public", check["detail"])

    def test_doctor_names_a_real_failure(self):
        check = _check_solana(settings(), transport([{"method": "POST", "url": "https://rpc.test", **resp(500, {"error": "boom"})}]))
        self.assertEqual(check["status"], "failed")

    def test_strict_turns_a_grounding_problem_into_exit_3(self):
        ledger = EvidenceLedger()
        ledger.add("price.usd", "Price", 1.5, unit="usd", source="CoinGecko", endpoint="/x", as_of="2026-12-03T00:00:00Z")
        report = SimpleNamespace(memo="A fabricated $9,999 figure sits on this line.\n", ledger=ledger, symbol="TEST", mint="T" * 32)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "memo.md")
            strict = SimpleNamespace(json=False, out=out, out_dir=tmp, quiet=True, strict=True)
            self.assertEqual(_emit_report(report, strict), 3)
            lenient = SimpleNamespace(json=False, out=out, out_dir=tmp, quiet=True, strict=False)
            self.assertEqual(_emit_report(report, lenient), 0)

    def test_strict_passes_a_clean_memo(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "memo.md")
            code = main(["scan", "--mint", BONK, "--fixtures", DEMO, "--out", out, "--quiet", "--strict"])
            self.assertEqual(code, 0)
            code = main(["demo", "--out-dir", tmp, "--strict"])
            self.assertEqual(code, 0)

    def test_missing_fixture_is_reported_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = os.path.join(tmp, "empty.json")
            with open(empty, "w", encoding="utf-8") as fh:
                json.dump({"name": "empty", "responses": []}, fh)
            code = main(["scan", "--mint", BONK, "--fixtures", empty, "--quiet", "--out", os.path.join(tmp, "x.md")])
            self.assertEqual(code, 1)  # a missing recording is a hard replay error, not silently ignored
            self.assertFalse(os.path.exists(os.path.join(tmp, "x.md")))


if __name__ == "__main__":
    unittest.main()
