from __future__ import annotations

import unittest

from sentinel.errors import NotFound, PlanNotAllowed, RateLimited
from sentinel.sources.coingecko import CoingeckoClient
from sentinel.sources.geckoterminal import GeckoTerminalClient
from tests.support import coin_payload, gt_pools_payload, gt_token_payload, market_payload, resp, settings, transport

MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


class TestCoingeckoClient(unittest.TestCase):
    def client(self, responses):
        return CoingeckoClient(transport(responses), settings())

    def test_coin_by_contract_normalises_the_answer(self):
        cg = self.client([{"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{MINT}", **resp(200, coin_payload())}])
        coin, meta = cg.coin_by_contract("solana", MINT)
        self.assertEqual(coin["id"], "bonk")
        self.assertEqual(coin["symbol"], "BONK")
        self.assertTrue(meta.url.endswith(MINT))

    def test_coin_by_contract_returns_none_on_404(self):
        cg = self.client([{"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{MINT}", **resp(404, {"error": "coin not found"})}])
        coin, meta = cg.coin_by_contract("solana", MINT)
        self.assertIsNone(coin)
        self.assertIsNone(meta)

    def test_plan_gated_endpoint_raises_plan_not_allowed(self):
        body = {"status": {"error_code": 401, "error_message": "Requests without API key are not allowed for this endpoint."}}
        cg = self.client([{"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{MINT}", **resp(401, body)}])
        with self.assertRaises(PlanNotAllowed):
            cg.onchain_token("solana", MINT)

    def test_throttle_raises_rate_limited(self):
        cg = self.client([{"method": "GET", "url": f"https://api.coingecko.com/api/v3/coins/solana/contract/{MINT}", **resp(429, "Throttled")}])
        with self.assertRaises(RateLimited):
            cg.coin_by_contract("solana", MINT)

    def test_market_data_tolerates_absent_fields(self):
        payload = market_payload()
        payload["market_data"]["price_change_percentage_7d"] = None
        del payload["market_data"]["market_cap"]
        cg = self.client([{"method": "GET", "url": "https://api.coingecko.com/api/v3/coins/bonk?community_data=false&developer_data=false&localization=false&market_data=true&sparkline=false&tickers=false", **resp(200, payload)}])
        market, meta = cg.coin_market("bonk")
        self.assertAlmostEqual(market["price_usd"], 0.00000213)
        self.assertIsNone(market["market_cap_usd"])
        self.assertIsNone(market["change_7d_pct"])
        self.assertEqual(market["change_24h_pct"], -0.96)
        self.assertEqual(market["last_updated"], "2026-12-03T04:00:00Z")

    def test_market_chart_returns_series(self):
        payload = {"prices": [[1_795_737_600_000, 2.17e-06], [1_795_824_000_000, 2.18e-06]]}
        cg = self.client([{"method": "GET", "url": "https://api.coingecko.com/api/v3/coins/bonk/market_chart?days=7&interval=daily&vs_currency=usd", **resp(200, payload)}])
        points, _ = cg.market_chart("bonk", days=7)
        self.assertEqual(len(points), 2)
        self.assertEqual(points[0][0], 1_795_737_600_000)

    def test_onchain_pools_are_flattened(self):
        payload = gt_pools_payload(MINT, pool_address="POOL1", reserve=215748.84)
        cg = self.client([{"method": "GET", "url": f"https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{MINT}/pools?page=1", **resp(200, payload)}])
        pools, _ = cg.onchain_pools("solana", MINT)
        self.assertEqual(len(pools), 1)
        self.assertEqual(pools[0]["address"], "POOL1")
        self.assertAlmostEqual(pools[0]["reserve_usd"], 215748.84)
        self.assertEqual(pools[0]["transactions_24h"]["unique_traders"], 33)


class TestGeckoTerminalClient(unittest.TestCase):
    def client(self, responses):
        return GeckoTerminalClient(transport(responses), settings())

    def test_token_fills_missing_fields_with_none(self):
        gt = self.client([{"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{MINT}", **resp(200, gt_token_payload(MINT, reserve=None))}])
        token, meta = gt.token("solana", MINT)
        self.assertEqual(token["symbol"], "PQC")
        self.assertIsNone(token["total_reserve_in_usd"])
        self.assertEqual(meta.source, "GeckoTerminal")

    def test_pool_list_is_normalised(self):
        gt = self.client([{"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{MINT}/pools?page=1", **resp(200, gt_pools_payload(MINT))}])
        pools, _ = gt.token_pools("solana", MINT)
        self.assertEqual(pools[0]["pool_created_at"], "2026-12-03T04:47:30Z")
        self.assertEqual(pools[0]["base_token_id"], f"solana_{MINT}")

    def test_404_is_not_found(self):
        gt = self.client([{"method": "GET", "url": f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{MINT}", **resp(404, {"status": "not found"})}])
        with self.assertRaises(NotFound):
            gt.token("solana", MINT)


if __name__ == "__main__":
    unittest.main()
