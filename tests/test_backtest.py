from __future__ import annotations

import unittest

from sentinel.backtest import evaluate, facts_from_record, label_for, render_report


def case(symbol: str, ath: float, **overrides) -> dict:
    record = {
        "mint": f"{symbol}" * 8,
        "symbol": symbol,
        "observed_at": "2026-12-03T00:00:00Z",
        "listed": True,
        "market": {"price_usd": 1.0, "change_24h_pct": 1.0, "volume_24h_usd": 100_000.0},
        "reserve_provider_usd": 1_000_000.0,
        "main_pool": {"reserve_usd": 500_000.0, "volume_24h_usd": 50_000.0, "age_hours": 5_000.0,
                      "buys": 100, "sells": 100, "traders": 500},
        "authorities": {"mint": False, "freeze": False, "read": True},
        "top10_share_pct": 20.0,
        "holders": 5_000,
        "price_ath_change_pct": ath,
        "label": label_for(ath),
    }
    record.update(overrides)
    return record


class TestLabels(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(label_for(-99.0), "collapsed")
        self.assertEqual(label_for(-35.0), "survived")
        self.assertEqual(label_for(-60.0), "ambiguous")
        self.assertEqual(label_for(None), "unlabelled")


class TestFactsFromRecord(unittest.TestCase):
    def test_reserve_reconciliation_matches_the_agent(self):
        facts = facts_from_record(case("A", -99.0, reserve_provider_usd=100.0, main_pool={"reserve_usd": 200.0}))
        self.assertEqual(facts.liquidity_usd, 200.0)
        self.assertTrue(facts.reserve_inconsistent)
        self.assertEqual(facts.liquidity_key, "pool.reserve_usd")

    def test_turnover_uses_the_same_pool(self):
        facts = facts_from_record(case("B", -10.0, main_pool={"reserve_usd": 100_000.0, "volume_24h_usd": 2_000_000.0}))
        self.assertAlmostEqual(facts.dex_turnover_ratio, 20.0)

    def test_missing_authorities_stay_unknown(self):
        facts = facts_from_record(case("C", -10.0, authorities={"mint": None, "freeze": None, "read": False}))
        self.assertIsNone(facts.mint_authority_active)


class TestEvaluate(unittest.TestCase):
    def setUp(self):
        self.cases = [
            case("RUG", -99.0, authorities={"mint": True, "freeze": True, "read": True}),
            case("FINE", -10.0),
            case("DOWN", -99.0),
            case("MID", -50.0),  # ambiguous: excluded from precision/recall
        ]
        self.result = evaluate(self.cases)

    def test_only_labelled_cases_are_scored(self):
        self.assertEqual(len(self.result.labelled), 3)
        self.assertEqual(self.result.collapsed, 2)
        self.assertEqual(self.result.survived, 1)

    def test_rule_scores_are_consistent(self):
        r001 = self.result.rules["R001"]
        self.assertEqual((r001.true_positive, r001.false_positive, r001.false_negative), (1, 0, 1))
        self.assertEqual(r001.precision, 1.0)
        self.assertEqual(r001.recall, 0.5)

    def test_any_flag_and_grade_rows(self):
        self.assertEqual(self.result.any_flag.true_positive, 1)
        self.assertEqual(self.result.any_flag.false_positive, 0)
        self.assertEqual(self.result.any_flag.false_negative, 1)
        self.assertEqual(self.result.grades["A"], {"collapsed": 1, "survived": 1})
        self.assertIn("D", self.result.grades)

    def test_report_mentions_the_numbers_and_the_caveat(self):
        text = render_report(self.result)
        self.assertIn("Per-rule precision and recall", text)
        self.assertIn("not as detection accuracy", text.replace("so read the numbers as *separation*, ", ""))

    def test_report_survives_an_empty_case_file(self):
        text = render_report(evaluate([]))
        self.assertIn("0 mints scanned", text)


if __name__ == "__main__":
    unittest.main()
