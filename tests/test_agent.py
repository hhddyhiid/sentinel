from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone

from sentinel.cli import build_agent
from sentinel.evidence import validate_grounding
from tests.support import (
    coin_payload,
    gt_pools_payload,
    gt_token_payload,
    largest_accounts_payload,
    market_payload,
    mint_account_payload,
    resp,
    rpc,
    settings,
    transport,
)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "fixtures", "demo-long-tail.json")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
PQC = "GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump"
FROZEN = datetime(2026, 12, 3, 5, 0, 0, tzinfo=timezone.utc)


def frozen_clock():
    return FROZEN


@unittest.skipUnless(os.path.exists(DEMO), "demo fixture not recorded")
class TestRecordedScenario(unittest.TestCase):
    def setUp(self):
        from sentinel.transport import FixtureTransport

        self.fixture = FixtureTransport.from_file(DEMO)
        self.agent = build_agent(settings(solana_rpc_url="https://api.mainnet-beta.solana.com"), self.fixture, clock=frozen_clock)

    def test_indexed_token_is_graded_and_grounded(self):
        report = self.agent.scan(BONK)
        self.assertEqual(report.symbol, "BONK")
        self.assertIn(report.grade, {"A", "B"})
        self.assertEqual(validate_grounding(report.memo, report.ledger), [])
        self.assertIsNone(report.assessment.by_code("R001"))
        self.assertIsNone(report.assessment.by_code("R003"))

    def test_degradation_is_recorded_not_hidden(self):
        report = self.agent.scan(BONK)
        statuses = {(s.name, s.status) for s in report.steps}
        self.assertIn(("onchain.coingecko", "degraded"), statuses)
        self.assertIn(("onchain.fallback", "degraded"), statuses)
        self.assertIn(("solana.holders", "degraded"), statuses)
        # The holder gap is a named data gap, not a zero.
        self.assertIsNone(report.ledger.value_of("holders.top10_share"))
        self.assertIn("RateLimited", report.ledger.display("holders.top10_share"))

    def test_unlisted_token_falls_back_to_onchain_data(self):
        report = self.agent.scan(PQC)
        self.assertEqual(report.symbol, "PQC")
        self.assertEqual(report.assessment.by_code("R009").score, 12.0)
        self.assertIsNotNone(report.assessment.by_code("R003"))
        self.assertEqual(report.assessment.by_code("R008").severity, "info")
        self.assertEqual(validate_grounding(report.memo, report.ledger), [])
        self.assertTrue(report.ledger.value_of("pool.reserve_usd"))

    def test_cex_volume_no_longer_trips_the_churn_rule(self):
        """S-P1-4: all-venue volume over one pool's reserve was never a turnover."""
        report = self.agent.scan(BONK)
        self.assertIsNone(report.assessment.by_code("R007"))
        self.assertGreater(report.ledger.value_of("volume.usd_24h"), report.ledger.value_of("volume.dex_24h"))
        self.assertIn("all venues", report.memo)
        self.assertIn("listed DEX pools", report.memo)

    def test_reserve_smaller_than_its_own_pool_is_resolved_and_reported(self):
        """S-P1-5: a total below one of its pools is impossible; the pool figure wins."""
        report = self.agent.scan(PQC)
        provider = report.ledger.value_of("onchain.reserve_usd")
        pool = report.ledger.value_of("pool.reserve_usd")
        self.assertLess(provider, pool)
        gap = report.assessment.by_code("R015")
        self.assertIsNotNone(gap)
        self.assertEqual(gap.severity, "info")
        self.assertIn("Reserve totals disagree", report.memo)
        # R003 is scored against the reconciled figure, which is the pool reserve.
        self.assertIn("pool.reserve_usd", report.assessment.by_code("R003").evidence_keys)

    def test_fdv_is_computed_when_no_provider_reports_it(self):
        """S-P2-16: the unlisted token has a price and a supply, so FDV is derivable."""
        report = self.agent.scan(PQC)
        fdv = report.ledger.value_of("market.fdv_usd")
        self.assertIsNotNone(fdv)
        self.assertAlmostEqual(fdv, report.ledger.value_of("price.usd") * report.ledger.value_of("supply.tokens"), places=0)
        self.assertEqual(report.ledger.get("market.fdv_usd").source, "Sentinel (computed)")
        self.assertIn("Fully diluted valuation", report.memo)

    def test_holder_count_gap_is_cited_and_listed(self):
        """S-P1-7: "not available" must still carry an evidence entry."""
        report = self.agent.scan(BONK)
        entry = report.ledger.get("holders.count")
        self.assertIsNotNone(entry)
        self.assertIsNone(entry.value)
        self.assertIn("holder count", entry.missing_reason)
        self.assertIn("R014", [g.code for g in report.assessment.gaps])
        self.assertIn("Holder count | unavailable (provider did not return a holder count)", report.memo)

    def test_verdict_never_contradicts_the_flags(self):
        for mint in (BONK, PQC):
            report = self.agent.scan(mint)
            verdict = report.memo.splitlines()[2]
            self.assertTrue(verdict.startswith("**Verdict:"))
            if report.assessment.actionable:
                self.assertNotIn("no material risk flags", verdict)
                for finding in report.assessment.actionable:
                    self.assertIn(finding.code, verdict)
            else:
                self.assertIn("no material risk flags", verdict)

    def test_memo_carries_citations_and_attribution(self):
        report = self.agent.scan(BONK)
        self.assertIn("[E", report.memo)
        self.assertIn("provided by", report.memo)
        self.assertIn("## Sources", report.memo)

    def test_json_side_is_complete(self):
        payload = self.agent.scan(PQC).as_dict()
        for key in ("mint", "grade", "score", "findings", "steps", "evidence"):
            self.assertIn(key, payload)
        entry = next(e for e in payload["evidence"] if e["key"] == "pool.reserve_usd")
        self.assertTrue(entry["source"])
        self.assertTrue(entry["endpoint"])
        self.assertTrue(entry["as_of"])


class TestSyntheticScenarios(unittest.TestCase):
    def test_live_mint_authority_drives_the_worst_grade(self):
        responses = [
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{PQC}", **resp(404, {"error": "not found"})},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{PQC}", **resp(401, {"status": {"error_code": 401}})},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{PQC}", **resp(200, gt_token_payload(PQC, reserve=400.0))},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{PQC}/pools?page=1", **resp(200, gt_pools_payload(PQC, reserve=400.0))},
            rpc("getAccountInfo", [PQC, {"encoding": "jsonParsed"}], result=mint_account_payload(PQC, mint_authority="AUTH111")),
            rpc("getTokenSupply", [PQC], result={"context": {"slot": 1}, "value": {"amount": "1000000000000000", "decimals": 6, "uiAmount": 1e9}}),
            rpc("getTokenLargestAccounts", [PQC], result=largest_accounts_payload([900_000_000.0], decimals=6)),
        ]
        agent = build_agent(settings(), transport(responses), clock=frozen_clock)
        report = agent.scan(PQC)
        self.assertEqual(report.assessment.by_code("R001").score, 40.0)
        self.assertEqual(report.assessment.by_code("R004").severity, "high")
        self.assertIn(report.grade, {"D", "F"})
        self.assertEqual(validate_grounding(report.memo, report.ledger), [])

    def test_every_provider_failing_still_produces_a_guarded_report(self):
        responses = [
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{PQC}", **resp(500, {"error": "boom"})},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{PQC}", **resp(403, {})},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{PQC}", **resp(503, {})},
            rpc("getAccountInfo", [PQC, {"encoding": "jsonParsed"}], result=None, error={"code": 429, "message": "Too many requests"}),
            rpc("getTokenLargestAccounts", [PQC], result=None, error={"code": 429, "message": "Too many requests"}),
        ]
        agent = build_agent(settings(), transport(responses), clock=frozen_clock)
        report = agent.scan(PQC)
        self.assertNotEqual(report.grade, "A")
        self.assertIsNotNone(report.assessment.by_code("R012"))
        self.assertIsNotNone(report.assessment.by_code("R013"))
        self.assertEqual(validate_grounding(report.memo, report.ledger), [])
        self.assertTrue(report.memo)
        # Every table row must carry an evidence id, even when every provider failed.
        # (The Mint row is a base58 address and is allowed to stand alone.)
        rows = [
            line
            for line in report.memo.splitlines()
            if line.startswith("|") and "[E" not in line and "---" not in line
        ]
        allowed = ("| Item | Value", "| Metric | Value", "| Check | Result", "| Mint |")
        self.assertEqual([line for line in rows if not line.startswith(allowed)], [])

    def test_seven_day_change_is_computed_when_the_field_is_absent(self):
        market = market_payload()
        market["market_data"]["price_change_percentage_7d"] = None
        responses = [
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{BONK}", **resp(200, coin_payload())},
            {"method": "GET", "url": "https://api.coingecko.com/api/v3/coins/bonk?community_data=false&developer_data=false&localization=false&market_data=true&sparkline=false&tickers=false", **resp(200, market)},
            {"method": "GET", "url": "https://api.coingecko.com/api/v3/coins/bonk/market_chart?days=7&interval=daily&vs_currency=usd", **resp(200, {"prices": [[1_795_737_600_000, 2.0e-06], [1_795_824_000_000, 2.2e-06]]})},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{BONK}", **resp(200, {"data": {"attributes": {"total_reserve_in_usd": 1_000_000.0, "holders": 1000}}})},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{BONK}/pools?page=1", **resp(200, gt_pools_payload(BONK, reserve=1_000_000.0))},
            rpc("getAccountInfo", [BONK, {"encoding": "jsonParsed"}], result=mint_account_payload(BONK, supply="1000000000000000")),
            rpc("getTokenSupply", [BONK], result={"context": {"slot": 1}, "value": {"amount": "1000000000000000", "decimals": 6, "uiAmount": 1e9}}),
            rpc("getTokenLargestAccounts", [BONK], result=largest_accounts_payload([10_000_000.0], decimals=6)),
        ]
        agent = build_agent(settings(), transport(responses), clock=frozen_clock)
        report = agent.scan(BONK)
        self.assertAlmostEqual(report.ledger.value_of("price.change_7d"), 10.0, places=2)
        self.assertEqual(validate_grounding(report.memo, report.ledger), [])

    def test_market_data_in_the_contract_lookup_saves_the_second_call(self):
        """One call instead of two: the contract answer already carries market_data."""
        contract = coin_payload()
        contract["market_data"] = market_payload(price=0.0000025)["market_data"]
        responses = [
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{BONK}", **resp(200, contract)},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{BONK}", **resp(401, {})},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{BONK}", **resp(200, gt_token_payload(BONK, reserve=1_000_000.0))},
            {"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{BONK}/pools?page=1", **resp(200, gt_pools_payload(BONK, reserve=1_000_000.0))},
            rpc("getAccountInfo", [BONK, {"encoding": "jsonParsed"}], result=mint_account_payload(BONK)),
            rpc("getTokenSupply", [BONK], result={"context": {"slot": 1}, "value": {"amount": "1000000000000000", "decimals": 6, "uiAmount": 1e9}}),
            rpc("getTokenLargestAccounts", [BONK], result=largest_accounts_payload([10_000_000.0], decimals=6)),
        ]
        fixture = transport(responses)
        report = build_agent(settings(), fixture, clock=frozen_clock).scan(BONK)
        self.assertEqual(report.ledger.value_of("price.usd"), 0.0000025)
        self.assertFalse([url for _, url in fixture.calls if "/coins/bonk" in url])
        self.assertEqual(validate_grounding(report.memo, report.ledger), [])

    def test_onchain_coingecko_path_is_preferred_when_it_works(self):
        responses = [
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{BONK}", **resp(200, coin_payload())},
            {"method": "GET", "url": "https://api.coingecko.com/api/v3/coins/bonk?community_data=false&developer_data=false&localization=false&market_data=true&sparkline=false&tickers=false", **resp(200, market_payload())},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{BONK}", **resp(200, {"data": {"attributes": {"total_reserve_in_usd": 500_000.0, "holders": 1234}}})},
            {"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{BONK}/pools?page=1", **resp(200, gt_pools_payload(BONK, reserve=500_000.0))},
            rpc("getAccountInfo", [BONK, {"encoding": "jsonParsed"}], result=mint_account_payload(BONK)),
            rpc("getTokenSupply", [BONK], result={"context": {"slot": 1}, "value": {"amount": "1000000000000000", "decimals": 6, "uiAmount": 1e9}}),
            rpc("getTokenLargestAccounts", [BONK], result=largest_accounts_payload([10_000_000.0], decimals=6)),
        ]
        fixture = transport(responses)
        agent = build_agent(settings(), fixture, clock=frozen_clock)
        report = agent.scan(BONK)
        self.assertEqual(report.ledger.get("onchain.reserve_usd").source, "CoinGecko")
        self.assertEqual(report.ledger.value_of("holders.count"), 1234)
        self.assertFalse([url for _, url in fixture.calls if "geckoterminal" in url])


if __name__ == "__main__":
    unittest.main()
