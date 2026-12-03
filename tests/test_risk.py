from __future__ import annotations

import unittest

from sentinel.config import Thresholds
from sentinel.risk import Facts, assess, grade_for


class TestRules(unittest.TestCase):
    def test_verdict_summary_names_every_flag_it_reports(self):
        result = assess(Facts(liquidity_usd=1_000.0, pool_age_hours=2.0, listed_on_coingecko=False, mint_authority_active=False, top10_share_pct=10.0))
        summary = result.summary()
        self.assertTrue(result.actionable)
        for finding in result.actionable:
            self.assertIn(finding.code, summary)
        self.assertNotIn("no material risk flags", summary)

    def test_a_clean_sheet_still_names_its_data_gaps(self):
        result = assess(Facts(liquidity_usd=1_000_000.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertEqual(result.actionable, [])
        self.assertTrue(result.gaps)
        self.assertIn("data gap", result.summary())
        self.assertNotEqual(result.summary(), "no material risk flags")

    def test_clean_token_has_no_actionable_findings(self):
        facts = Facts(
            price_usd=1.0,
            change_24h_pct=2.0,
            liquidity_usd=1_000_000.0,
            volume_24h_usd=100_000.0,
            top10_share_pct=25.0,
            mint_authority_active=False,
            freeze_authority_active=False,
            pool_age_hours=500.0,
            buys_24h=100,
            sells_24h=90,
            unique_traders_24h=400,
            listed_on_coingecko=True,
        )
        result = assess(facts)
        self.assertEqual(result.actionable, [])
        self.assertEqual(result.grade, "A")
        self.assertEqual(result.total, 0.0)

    def test_mint_authority_is_the_heaviest_single_flag(self):
        facts = Facts(mint_authority_active=True, freeze_authority_active=False, liquidity_usd=1_000_000.0, listed_on_coingecko=True, top10_share_pct=10.0)
        result = assess(facts)
        self.assertEqual(result.by_code("R001").score, 40.0)
        self.assertEqual(result.by_code("R001").severity, "critical")

    def test_freeze_authority_flag(self):
        result = assess(Facts(freeze_authority_active=True, liquidity_usd=1_000_000.0, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertEqual(result.by_code("R002").score, 25.0)

    def test_thin_liquidity_scales_with_the_shortfall(self):
        tight = assess(Facts(liquidity_usd=50_000.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertIsNone(tight.by_code("R003"))
        nearly_empty = assess(Facts(liquidity_usd=1_000.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertAlmostEqual(nearly_empty.by_code("R003").score, 29.6, places=1)
        empty = assess(Facts(liquidity_usd=0.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertEqual(empty.by_code("R003").score, 30.0)

    def test_concentration_rule_only_above_the_cap(self):
        ok = assess(Facts(top10_share_pct=60.0, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0))
        self.assertIsNone(ok.by_code("R004"))
        bad = assess(Facts(top10_share_pct=95.0, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0))
        self.assertAlmostEqual(bad.by_code("R004").score, 23.8, places=1)
        worst = assess(Facts(top10_share_pct=100.0, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0))
        self.assertEqual(worst.by_code("R004").score, 25.0)

    def test_drawdown_rule_needs_the_threshold(self):
        calm = assess(Facts(change_24h_pct=-19.9, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0, top10_share_pct=10.0))
        self.assertIsNone(calm.by_code("R005"))
        deep = assess(Facts(change_24h_pct=-40.0, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0, top10_share_pct=10.0))
        self.assertEqual(deep.by_code("R005").score, 15.0)

    def test_young_pool_and_unlisted(self):
        result = assess(Facts(pool_age_hours=2.0, listed_on_coingecko=False, mint_authority_active=False, liquidity_usd=1_000_000.0, top10_share_pct=10.0))
        self.assertEqual(result.by_code("R006").score, 10.0)
        self.assertEqual(result.by_code("R009").score, 12.0)

    def test_churn_compares_pool_volume_with_pool_reserve(self):
        facts = Facts(
            liquidity_usd=1_000_000.0,
            dex_volume_24h_usd=20_000_000.0,
            dex_liquidity_usd=1_000_000.0,
            dex_turnover_ratio=20.0,
            mint_authority_active=False,
            listed_on_coingecko=True,
            top10_share_pct=10.0,
        )
        finding = assess(facts).by_code("R007")
        self.assertIsNotNone(finding)
        self.assertIn("pool.volume_24h_usd", finding.evidence_keys)
        self.assertIn("pool.reserve_usd", finding.evidence_keys)

    def test_all_venue_volume_alone_cannot_trip_the_churn_rule(self):
        # BONK-shaped: 18.9M across all venues, 1.41M reserve, but only 3.1x on its own pool.
        facts = Facts(
            volume_24h_usd=18_940_000.0,
            liquidity_usd=1_410_000.0,
            dex_volume_24h_usd=673_491.0,
            dex_liquidity_usd=215_463.0,
            dex_turnover_ratio=673_491.0 / 215_463.0,
            mint_authority_active=False,
            listed_on_coingecko=True,
            top10_share_pct=10.0,
        )
        self.assertIsNone(assess(facts).by_code("R007"))

    def test_sell_pressure_requires_volume_of_sells(self):
        tiny = assess(Facts(buys_24h=1, sells_24h=4, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0, top10_share_pct=10.0))
        self.assertIsNone(tiny.by_code("R010"))
        heavy = assess(Facts(buys_24h=10, sells_24h=50, mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0, top10_share_pct=10.0))
        self.assertEqual(heavy.by_code("R010").score, 6.0)

    def test_unknown_authority_and_no_market_data_are_not_a_clean_sheet(self):
        result = assess(Facts())
        self.assertEqual(result.by_code("R012").score, 15.0)
        self.assertEqual(result.by_code("R013").score, 20.0)
        # Nothing was learned about the token, so it is not handed a middling C.
        self.assertEqual(result.grade, "N/A")
        self.assertTrue(result.unanswered)
        self.assertIn("not rated", result.summary())
        self.assertNotIn("no material risk flags", result.summary())

    def test_a_partially_read_token_is_still_graded(self):
        result = assess(Facts(price_usd=0.5, listed_on_coingecko=True))
        self.assertNotEqual(result.grade, "N/A")
        # R012 is unknown authority (high), which caps the B band at C.
        self.assertEqual(result.grade, "C")

    def test_holder_count_gap_is_a_named_data_gap(self):
        result = assess(Facts(liquidity_usd=1_000_000.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        gap = result.by_code("R014")
        self.assertIsNotNone(gap)
        self.assertEqual(gap.score, 0.0)
        self.assertIn("holders.count", gap.evidence_keys)
        self.assertIn(gap, result.gaps)

    def test_reserve_disagreement_is_a_named_data_gap(self):
        result = assess(Facts(liquidity_usd=1_690.0, reserve_inconsistent=True, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        gap = result.by_code("R015")
        self.assertIsNotNone(gap)
        self.assertTrue(gap.is_data_gap)
        self.assertIn("onchain.reserve_usd", gap.evidence_keys)

    def test_holder_gap_is_informational_only(self):
        result = assess(Facts(mint_authority_active=False, listed_on_coingecko=True, liquidity_usd=1_000_000.0))
        gap = result.by_code("R008")
        self.assertEqual(gap.score, 0.0)
        self.assertTrue(gap.is_data_gap)
        self.assertIn(gap, result.gaps)

    def test_total_is_capped(self):
        facts = Facts(
            mint_authority_active=True,
            freeze_authority_active=True,
            liquidity_usd=0.0,
            top10_share_pct=100.0,
            change_24h_pct=-90.0,
            pool_age_hours=0.1,
            volume_24h_usd=10_000_000.0,
            buys_24h=1,
            sells_24h=100,
            unique_traders_24h=2,
            listed_on_coingecko=False,
        )
        result = assess(facts)
        self.assertEqual(result.total, 100.0)
        self.assertEqual(result.grade, "F")

    def test_findings_are_sorted_worst_first(self):
        result = assess(Facts(mint_authority_active=True, freeze_authority_active=True, liquidity_usd=100.0, listed_on_coingecko=True, top10_share_pct=90.0))
        scores = [f.score for f in result.findings]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_thresholds_are_configurable(self):
        loose = Thresholds(min_liquidity_usd=100.0, max_top10_pct=99.0)
        result = assess(Facts(liquidity_usd=1_000.0, top10_share_pct=95.0, mint_authority_active=False, listed_on_coingecko=True), loose)
        self.assertIsNone(result.by_code("R003"))
        self.assertIsNone(result.by_code("R004"))


class TestGradeCaps(unittest.TestCase):
    def test_a_medium_flag_cannot_sit_inside_grade_a(self):
        result = assess(Facts(liquidity_usd=1_000_000.0, pool_age_hours=2.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertEqual(result.by_code("R006").severity, "medium")
        self.assertEqual(grade_for(result.total), "A")
        self.assertEqual(result.grade, "B")

    def test_a_critical_flag_caps_the_grade_at_d(self):
        result = assess(Facts(mint_authority_active=True, liquidity_usd=1_000_000.0, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertEqual(grade_for(result.total), "C")
        self.assertEqual(result.grade, "D")

    def test_clean_token_keeps_its_band(self):
        result = assess(Facts(price_usd=1.0, liquidity_usd=1_000_000.0, mint_authority_active=False, listed_on_coingecko=True, top10_share_pct=10.0))
        self.assertEqual(result.grade, "A")


class TestGrades(unittest.TestCase):
    def test_band_edges(self):
        self.assertEqual(grade_for(0.0), "A")
        self.assertEqual(grade_for(14.9), "A")
        self.assertEqual(grade_for(15.0), "B")
        self.assertEqual(grade_for(34.9), "B")
        self.assertEqual(grade_for(35.0), "C")
        self.assertEqual(grade_for(54.9), "C")
        self.assertEqual(grade_for(55.0), "D")
        self.assertEqual(grade_for(74.9), "D")
        self.assertEqual(grade_for(75.0), "F")
        self.assertEqual(grade_for(100.0), "F")


if __name__ == "__main__":
    unittest.main()
