from __future__ import annotations

import unittest

from sentinel.errors import RateLimited, RpcError
from sentinel.sources.solana import SolanaRpcClient
from tests.support import largest_accounts_payload, mint_account_payload, rpc, settings, transport

MINT = "GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump"


class TestSolanaRpcClient(unittest.TestCase):
    def client(self, responses):
        return SolanaRpcClient(transport(responses), settings())

    def test_mint_info_reads_authorities_and_supply(self):
        payload = mint_account_payload(MINT, supply="1000000000000000", decimals=6, slot=476_842_574)
        sol = self.client([rpc("getAccountInfo", [MINT, {"encoding": "jsonParsed"}], result=payload)])
        info, meta = sol.get_mint_info(MINT)
        self.assertIsNone(info.mint_authority)
        self.assertIsNone(info.freeze_authority)
        self.assertEqual(info.decimals, 6)
        self.assertAlmostEqual(info.supply_tokens, 1_000_000_000.0)
        self.assertEqual(meta["slot"], 476_842_574)

    def test_live_authorities_are_reported_as_strings(self):
        payload = mint_account_payload(MINT, mint_authority="AUTH111", freeze_authority="AUTH222")
        sol = self.client([rpc("getAccountInfo", [MINT, {"encoding": "jsonParsed"}], result=payload)])
        info, _ = sol.get_mint_info(MINT)
        self.assertEqual(info.mint_authority, "AUTH111")
        self.assertEqual(info.freeze_authority, "AUTH222")

    def test_missing_account_returns_none(self):
        sol = self.client([rpc("getAccountInfo", [MINT, {"encoding": "jsonParsed"}], result={"context": {"slot": 1}, "value": None})])
        info, _ = sol.get_mint_info(MINT)
        self.assertIsNone(info)

    def test_non_mint_account_is_an_error(self):
        payload = {"context": {"slot": 1}, "value": {"data": {"parsed": {"type": "account", "info": {}}, "program": "spl-token"}}}
        sol = self.client([rpc("getAccountInfo", [MINT, {"encoding": "jsonParsed"}], result=payload)])
        with self.assertRaises(RpcError):
            sol.get_mint_info(MINT)

    def test_throttled_method_raises_rate_limited(self):
        sol = self.client([rpc("getTokenLargestAccounts", [MINT], error={"code": 429, "message": "Too many requests for a specific RPC call"})])
        with self.assertRaises(RateLimited):
            sol.get_largest_accounts(MINT)

    def test_other_rpc_errors_keep_the_code(self):
        sol = self.client([rpc("getTokenSupply", [MINT], error={"code": -32602, "message": "Invalid params"})])
        with self.assertRaises(RpcError) as ctx:
            sol.get_token_supply(MINT)
        self.assertEqual(ctx.exception.code, -32602)

    def test_get_health_accepts_the_ok_string(self):
        """S-P0-2: getHealth answers with the string "ok", not an object."""
        sol = self.client([rpc("getHealth", [], result="ok")])
        self.assertTrue(sol.get_health())

    def test_get_health_false_when_the_node_is_behind(self):
        sol = self.client([rpc("getHealth", [], result="behind")])
        self.assertFalse(sol.get_health())

    def test_health_does_not_break_the_context_reader(self):
        """The same _rpc path must keep working for object results afterwards."""
        sol = self.client(
            [
                rpc("getHealth", [], result="ok"),
                rpc("getAccountInfo", [MINT, {"encoding": "jsonParsed"}], result=mint_account_payload(MINT, slot=7)),
            ]
        )
        self.assertTrue(sol.get_health())
        info, meta = sol.get_mint_info(MINT)
        self.assertIsNotNone(info)
        self.assertEqual(meta["slot"], 7)

    def test_largest_accounts_are_parsed(self):
        payload = largest_accounts_payload([1000.0, 500.0, 250.0], decimals=6, slot=42)
        sol = self.client([rpc("getTokenLargestAccounts", [MINT], result=payload)])
        rows, meta = sol.get_largest_accounts(MINT)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["ui_amount"], 1000.0)
        self.assertEqual(meta["slot"], 42)


if __name__ == "__main__":
    unittest.main()
