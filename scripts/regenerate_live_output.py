"""Regenerate the committed memo from its recording, byte for byte.

``live_output/bonk-live.md`` is what the live capture in ``fixtures/live-bonk.json``
produced.  Replaying that file with the clock pinned to the capture's
``recorded_at`` makes the artefact reproducible: running this script on any
machine, at any time, prints exactly what is committed (or says it is stale).

The alternative - running ``scan --fixtures`` - stamps the wall clock of the
moment you run it, so the committed copy would drift every time someone
regenerated it, which is exactly how the v2 memo fell out of step with the code.

    python3 scripts/regenerate_live_output.py            # rewrite the memo
    python3 scripts/regenerate_live_output.py --check    # exit 1 if it is stale
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from sentinel.cli import build_agent  # noqa: E402 - after sys.path
from sentinel.clock import parse_iso  # noqa: E402
from sentinel.config import Settings  # noqa: E402
from sentinel.evidence import validate_grounding  # noqa: E402
from sentinel.transport import FixtureTransport  # noqa: E402

FIXTURE = os.path.join(ROOT, "fixtures", "live-bonk.json")
TARGET = os.path.join(ROOT, "live_output", "bonk-live.md")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def replay(fixture: str = FIXTURE, mint: str = BONK):
    """Replay ``fixture`` at its recorded time and return the Report."""
    transport = FixtureTransport.from_file(fixture)
    recorded = parse_iso(transport.recorded_at)
    if recorded is None:
        raise SystemExit(f"{fixture} has no usable recorded_at; cannot pin the clock")
    agent = build_agent(Settings.from_env(), transport, clock=lambda: recorded)
    return agent.scan(mint)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", default=FIXTURE)
    parser.add_argument("--mint", default=BONK)
    parser.add_argument("--out", default=TARGET)
    parser.add_argument("--check", action="store_true", help="exit 1 if the committed memo is stale")
    args = parser.parse_args(argv)

    report = replay(args.fixture, args.mint)
    memo = report.memo
    problems = validate_grounding(memo, report.ledger)
    if problems:
        print("[grounding] " + "; ".join(problems), file=sys.stderr)
        return 3

    relative = os.path.relpath(args.out, ROOT)
    if args.check:
        with open(args.out, "r", encoding="utf-8") as fh:
            committed = fh.read()
        if committed != memo:
            print(f"{relative} is stale; run scripts/regenerate_live_output.py", file=sys.stderr)
            return 1
        print(f"{relative} matches a fresh replay")
        return 0

    if os.path.exists(args.out):
        with open(args.out, "r", encoding="utf-8") as fh:
            if fh.read() == memo:
                print(f"{relative} already up to date")
                return 0
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(memo)
    print(f"wrote {relative}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
