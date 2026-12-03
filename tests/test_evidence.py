from __future__ import annotations

import unittest

from sentinel.evidence import (
    EvidenceLedger,
    check_citations,
    check_ungrounded_numbers,
    format_value,
    validate_grounding,
)


class TestFormatValue(unittest.TestCase):
    def test_usd_small_prices_keep_significant_digits(self):
        self.assertEqual(format_value(0.0000021345, "usd"), "$0.0000021345")
        self.assertEqual(format_value(0.0, "usd"), "$0.00")
        self.assertEqual(format_value(1_234.5, "usd"), "$1,234.50")

    def test_usd_compact(self):
        self.assertEqual(format_value(187_420_000.0, "usd_compact"), "$187.42M")
        self.assertEqual(format_value(1_698.9, "usd_compact"), "$1.70K")
        self.assertEqual(format_value(1_411_157.93, "usd_compact"), "$1.41M")

    def test_percent_and_signed(self):
        self.assertEqual(format_value(-18.06, "pct"), "-18.06%")
        self.assertEqual(format_value(12.5, "pct"), "+12.50%")
        self.assertEqual(format_value(60.0, "pct_plain"), "60.00%")

    def test_token_amount_scales(self):
        self.assertEqual(format_value(87_994_263_893_877.49, "token_amount"), "87.99T")
        self.assertEqual(format_value(1_000_000_000.0, "token_amount"), "1.00B")
        self.assertEqual(format_value(2_500.0, "token_amount"), "2,500")

    def test_hours_switch_to_days(self):
        self.assertEqual(format_value(0.21, "hours"), "0.2h")
        self.assertEqual(format_value(47.0, "hours"), "47.0h")
        self.assertEqual(format_value(5189.0, "hours"), "216.2d")

    def test_authority_and_score(self):
        self.assertEqual(format_value(False, "authority"), "revoked")
        self.assertEqual(format_value(True, "authority"), "active")
        self.assertEqual(format_value(51.4, "score"), "51/100")


class TestLedger(unittest.TestCase):
    def ledger(self) -> EvidenceLedger:
        ledger = EvidenceLedger()
        ledger.add("price.usd", "Price", 1.5, unit="usd", source="CoinGecko", endpoint="/coins/x", as_of="2026-12-03T00:00:00Z", url="https://api.test/x")
        return ledger

    def test_ids_are_sequential_and_citable(self):
        ledger = self.ledger()
        ledger.add("pool.reserve_usd", "Reserve", 10.0, unit="usd", source="CoinGecko", endpoint="/pools", as_of="2026-12-03T00:00:00Z")
        self.assertEqual(ledger.cite("price.usd"), "[E1]")
        self.assertEqual(ledger.cite("pool.reserve_usd"), "[E2]")
        self.assertEqual(ledger.display("price.usd"), "$1.50 [E1]")

    def test_duplicate_key_is_refused(self):
        ledger = self.ledger()
        with self.assertRaises(ValueError):
            ledger.add("price.usd", "Price", 2.0, unit="usd", source="CoinGecko", endpoint="/x", as_of="2026-12-03T00:00:00Z")

    def test_replace_keeps_the_same_id(self):
        ledger = self.ledger()
        ledger.add("price.usd", "Price", 2.0, unit="usd", source="GeckoTerminal", endpoint="/x", as_of="2026-12-03T00:00:00Z", replace=True)
        self.assertEqual(len(ledger.entries), 1)
        self.assertEqual(ledger.display("price.usd"), "$2.00 [E1]")

    def test_missing_entry_says_why(self):
        ledger = EvidenceLedger()
        ledger.mark_missing("holders.top10_share", "Top-10", source="Solana RPC", endpoint="getTokenLargestAccounts", as_of="2026-12-03T00:00:00Z", reason="RateLimited")
        self.assertEqual(ledger.display("holders.top10_share"), "unavailable (RateLimited) [E1]")
        self.assertIsNone(ledger.value_of("holders.top10_share"))

    def test_sources_are_distinct_in_order(self):
        ledger = self.ledger()
        ledger.add("x", "X", 1, source="CoinGecko", endpoint="/y", as_of="2026-12-03T00:00:00Z", url="https://api.test/y")
        self.assertEqual(len(ledger.sources()), 2)


class TestGrounding(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger()
        self.ledger.add("price.usd", "Price", 1.5, unit="usd", source="CoinGecko", endpoint="/x", as_of="2026-12-03T00:00:00Z")

    def test_orphan_citation_is_caught(self):
        problems = check_citations("Price was $1.50 [E9]", self.ledger)
        self.assertEqual(len(problems), 1)
        self.assertIn("E9", problems[0])

    def test_real_citation_passes(self):
        self.assertEqual(check_citations("Price was $1.50 [E1]", self.ledger), [])

    def test_invented_figure_is_caught(self):
        problems = check_ungrounded_numbers("The token has a $4,200,000 market cap and looks fine.", self.ledger)
        self.assertEqual(len(problems), 1)

    def test_cited_figure_passes(self):
        self.assertEqual(check_ungrounded_numbers("| Price | $1.50 [E1] |", self.ledger), [])

    def test_time_windows_addresses_and_timestamps_need_no_citation(self):
        text = "\n".join(
            [
                "The 24h change is inside the 7d band.",
                "Scanned 2026-12-03T05:00:52Z on solana.",
                "| Mint | `GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump` |",
            ]
        )
        self.assertEqual(check_ungrounded_numbers(text, self.ledger), [])

    def test_validate_combines_both_checks(self):
        text = "Price $1.50 [E1]\nA fabricated $99 figure sits here [E7]"
        problems = validate_grounding(text, self.ledger)
        self.assertEqual(len(problems), 1)


if __name__ == "__main__":
    unittest.main()
