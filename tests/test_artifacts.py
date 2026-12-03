"""Committed artefacts must still be what the code produces.

v2 shipped a `live_output/bonk-live.md` whose verdict line predated the change
that started mentioning data gaps, so the memo on disk disagreed with the memo a
judge got by replaying the same recording.  These tests pin the artefact to the
code: regenerate with `python3 scripts/regenerate_live_output.py`.
"""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone

from sentinel.evidence import validate_grounding

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "fixtures", "demo-long-tail.json")
LIVE = os.path.join(ROOT, "fixtures", "live-bonk.json")
LIVE_MEMO = os.path.join(ROOT, "live_output", "bonk-live.md")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
PQC = "GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump"
FROZEN = datetime(2026, 12, 3, 6, 26, 51, tzinfo=timezone.utc)


@unittest.skipUnless(os.path.exists(LIVE) and os.path.exists(LIVE_MEMO), "live capture not recorded")
class TestLiveOutput(unittest.TestCase):
    def test_committed_memo_matches_a_fresh_replay(self):
        from scripts.regenerate_live_output import replay

        with open(LIVE_MEMO, "r", encoding="utf-8") as fh:
            committed = fh.read()
        self.assertEqual(committed, replay(LIVE, BONK).memo)

    def test_committed_memo_names_its_data_gaps(self):
        """S-P0-3 / P1-4: the verdict may not read 'clean' above a list of gaps."""
        with open(LIVE_MEMO, "r", encoding="utf-8") as fh:
            text = fh.read()
        verdict = text.splitlines()[2]
        self.assertIn("2 data gaps remain", verdict)
        self.assertIn("R008", text)
        self.assertIn("R014", text)


@unittest.skipUnless(os.path.exists(DEMO), "demo fixture not recorded")
class TestReplayIsDeterministic(unittest.TestCase):
    def test_two_replays_with_the_same_clock_are_identical(self):
        from sentinel.cli import build_agent
        from sentinel.transport import FixtureTransport
        from tests.support import settings

        def scan(mint: str) -> str:
            agent = build_agent(
                settings(solana_rpc_url="https://api.mainnet-beta.solana.com"),
                FixtureTransport.from_file(DEMO),
                clock=lambda: FROZEN,
            )
            report = agent.scan(mint)
            self.assertEqual(validate_grounding(report.memo, report.ledger), [])
            return report.memo

        for mint in (BONK, PQC):
            self.assertEqual(scan(mint), scan(mint))


if __name__ == "__main__":
    unittest.main()
