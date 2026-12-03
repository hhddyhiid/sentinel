"""Command line interface: ``python -m sentinel <command>``.

Commands
--------
scan     one mint -> one memo (markdown, or JSON with --json)
brief    several mints -> a ranked markdown brief
scout    pull the newest Solana pools and scan their base tokens
serve    the read-only web demo (``http://127.0.0.1:8765``)
doctor   show the effective configuration and check the providers
demo     replay the bundled offline scenario (no network, no API key)

Exit codes: 0 success, 1 a provider/replay error, 2 usage, 3 a grounding
failure under ``--strict`` (a memo that cites something the ledger does not
have must not pass a CI gate).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Sequence

from .agent import DueDiligenceAgent
from .clock import utcnow
from .config import Settings
from .errors import FixtureMissing, RateLimited, SentinelError
from .evidence import validate_grounding
from .memo import render_brief
from .sources.coingecko import CoingeckoClient
from .sources.geckoterminal import GeckoTerminalClient
from .sources.solana import SolanaRpcClient
from .transport import FixtureTransport, RecordingTransport, RequestsTransport

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_DIR = os.path.join(ROOT, "fixtures")
DEFAULT_OUT_DIR = "reports"
STRICT_EXIT = 3


def build_agent(settings: Settings, transport, clock=utcnow) -> DueDiligenceAgent:
    return DueDiligenceAgent(
        settings=settings,
        coingecko=CoingeckoClient(transport, settings, clock),
        geckoterminal=GeckoTerminalClient(transport, settings, clock),
        solana=SolanaRpcClient(transport, settings, clock),
        clock=clock,
    )


def _transport_for(args, settings: Settings):
    if getattr(args, "fixtures", None):
        transport = FixtureTransport.from_file(args.fixtures)
    else:
        transport = RequestsTransport(retries=settings.http_retries, backoff=settings.http_backoff)
    if getattr(args, "record", None):
        transport = RecordingTransport(transport, args.record)
    return transport


def _write(path: str, text: str) -> str:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _report_path(out_dir: str, report) -> str:
    stem = f"{report.symbol.lower()}-{report.mint[:6]}".replace("/", "-")
    return os.path.join(out_dir, f"{stem}.md")


def _report_grounding(report) -> list[str]:
    return validate_grounding(report.memo, report.ledger)


def _emit_report(report, args) -> int:
    if getattr(args, "json", False):
        payload = json.dumps(report.as_dict(), indent=2, ensure_ascii=False)
        if getattr(args, "out", None):
            _write(args.out, payload + "\n")
            print(f"wrote {args.out}")
        else:
            print(payload)
        return 0

    problems = _report_grounding(report)
    if problems:
        print("[grounding] " + "; ".join(problems), file=sys.stderr)

    out = getattr(args, "out", None) or _report_path(getattr(args, "out_dir", DEFAULT_OUT_DIR), report)
    _write(out, report.memo)
    if not getattr(args, "quiet", False):
        print(report.memo)
    print(f"wrote {out}")
    if problems and getattr(args, "strict", False):
        print(f"[strict] {len(problems)} grounding problem(s); exiting {STRICT_EXIT}", file=sys.stderr)
        return STRICT_EXIT
    return 0


# --------------------------------------------------------------------------- #
def cmd_scan(args) -> int:
    settings = Settings.from_env()
    if args.network:
        settings = Settings(**{**settings.__dict__, "network": args.network})
    agent = build_agent(settings, _transport_for(args, settings))
    report = agent.scan(args.mint.strip())
    return _emit_report(report, args)


def cmd_brief(args) -> int:
    settings = Settings.from_env()
    agent = build_agent(settings, _transport_for(args, settings))
    mints = list(args.mint or [])
    if args.file:
        with open(args.file, "r", encoding="utf-8") as fh:
            mints.extend(line.strip() for line in fh if line.strip() and not line.startswith("#"))
    if not mints:
        print("brief needs --mint or --file", file=sys.stderr)
        return 2
    reports = agent.brief(mints, limit=args.limit)
    if args.json:
        payload = json.dumps([r.as_dict() for r in reports], indent=2, ensure_ascii=False)
        print(payload)
        return 0
    problems = [p for r in reports for p in _report_grounding(r)]
    if problems:
        print("[grounding] " + "; ".join(problems), file=sys.stderr)
    text = render_brief(reports)
    out = args.out or os.path.join(args.out_dir, "brief.md")
    _write(out, text)
    print(text)
    print(f"wrote {out}")
    if problems and args.strict:
        print(f"[strict] {len(problems)} grounding problem(s); exiting {STRICT_EXIT}", file=sys.stderr)
        return STRICT_EXIT
    return 0


def cmd_scout(args) -> int:
    settings = Settings.from_env()
    transport = _transport_for(args, settings)
    gt = GeckoTerminalClient(transport, settings)
    pools, meta = gt.new_pools(settings.network)
    mints: list[str] = []
    for pool in pools:
        token_id = pool.get("base_token_id") or ""
        address = token_id.split("_", 1)[1] if "_" in token_id else ""
        if address and address not in mints:
            mints.append(address)
    if args.limit:
        mints = mints[: args.limit]
    if not mints:
        print("no new pools returned", file=sys.stderr)
        return 1
    agent = build_agent(settings, transport)
    reports = agent.brief(mints, limit=len(mints))
    text = render_brief(reports)
    out = args.out or os.path.join(args.out_dir, "scout.md")
    _write(out, text)
    print(text)
    print(f"wrote {out}")
    return 0


def cmd_serve(args) -> int:
    from .web import serve

    fixtures = args.fixtures or os.path.join(DEMO_DIR, "demo-long-tail.json")
    return serve(args.host, args.port, fixtures, allow_live=args.allow_live)


# --------------------------------------------------------------------------- #
def _check_coingecko(settings: Settings, transport) -> dict[str, str]:
    try:
        answered = CoingeckoClient(transport, settings).ping()
    except RateLimited as exc:
        plan = "public" if settings.coingecko_plan == "public" else settings.coingecko_plan
        return {
            "status": "degraded",
            "detail": (
                f"HTTP {exc.status} on /ping - the {plan} plan throttles per minute, so this is a normal state, "
                "not a broken setup. Set COINGECKO_API_KEY or wait a minute; the recorded demo needs neither."
            ),
        }
    except Exception as exc:  # noqa: BLE001 - doctor reports, it does not raise
        return {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}
    if answered:
        plan = "public (no key)" if settings.coingecko_plan == "public" else settings.coingecko_plan
        return {"status": "ok", "detail": f"/ping answered; plan {plan}"}
    return {"status": "degraded", "detail": "/ping answered without the expected field"}


def _check_solana(settings: Settings, transport) -> dict[str, str]:
    try:
        healthy = SolanaRpcClient(transport, settings).get_health()
    except RateLimited as exc:
        return {"status": "degraded", "detail": f"HTTP {exc.status} from the RPC endpoint; retry shortly"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}
    if healthy:
        return {"status": "ok", "detail": "getHealth answered 'ok'"}
    return {"status": "degraded", "detail": "getHealth answered, but not with 'ok'"}


def cmd_doctor(args) -> int:
    settings = Settings.from_env()
    print(json.dumps(settings.redacted(), indent=2, ensure_ascii=False))
    if args.fixtures:
        print(f"fixtures: {args.fixtures} (offline mode, providers are not contacted)")
        return 0
    transport = RequestsTransport(retries=0)
    checks = {
        "coingecko": _check_coingecko(settings, transport),
        "solana_rpc": _check_solana(settings, transport),
    }
    print(json.dumps(checks, indent=2))
    failed = [name for name, result in checks.items() if result["status"] == "failed"]
    if failed:
        print(f"doctor: {', '.join(failed)} unreachable. The recorded demo still works: python3 -m sentinel demo", file=sys.stderr)
        return 1
    print("doctor: providers reachable. Live scans are available.")
    return 0


def cmd_backtest(args) -> int:
    from .backtest import evaluate, load_cases, render_report

    path = args.cases or os.path.join(ROOT, "backtest", "cases.json")
    if not os.path.exists(path):
        print(f"no case file at {path}; run scripts/build_backtest.py first", file=sys.stderr)
        return 2
    text = render_report(evaluate(load_cases(path)))
    if args.out:
        _write(args.out, text)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


def cmd_demo(args) -> int:
    scenario = args.fixtures or os.path.join(DEMO_DIR, "demo-long-tail.json")
    args.fixtures = scenario
    settings = Settings.from_env()
    transport = FixtureTransport.from_file(scenario)
    agent = build_agent(settings, transport)
    mints = args.mint or list(_demo_mints(scenario))
    reports = [agent.scan(m) for m in mints]
    out_dir = args.out_dir or "demo_output"
    problems = 0
    for report in reports:
        issues = _report_grounding(report)
        problems += len(issues)
        _write(_report_path(out_dir, report), report.memo)
        flag = "" if not issues else f" (grounding issues: {len(issues)})"
        print(f"{report.symbol:>8}  grade {report.grade}  score {report.score:>5}  {report.mint}{flag}")
    brief = render_brief(sorted(reports, key=lambda r: -r.score))
    _write(os.path.join(out_dir, "brief.md"), brief)
    print(f"wrote {out_dir}/ ({len(reports)} memos + brief.md)")
    if problems and args.strict:
        print(f"[strict] {problems} grounding problem(s); exiting {STRICT_EXIT}", file=sys.stderr)
        return STRICT_EXIT
    return 0


def _demo_mints(scenario: str):
    with open(scenario, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("mints", [])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sentinel", description="Grounded due diligence for long-tail Solana tokens.")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p, out_default: str) -> None:
        p.add_argument("--fixtures", help="replay recorded responses from this scenario file (offline)")
        p.add_argument("--record", help="write every exchange to this scenario file as it runs")
        p.add_argument("--out-dir", default=out_default)
        p.add_argument("--out", help="exact output path")
        p.add_argument("--json", action="store_true", help="print JSON instead of markdown")
        p.add_argument("--quiet", action="store_true", help="do not echo the memo to stdout")
        p.add_argument("--strict", action="store_true", help="exit 3 if the grounding check finds a problem")

    scan = sub.add_parser("scan", help="scan one mint")
    scan.add_argument("--mint", required=True)
    scan.add_argument("--network", default=None)
    common(scan, DEFAULT_OUT_DIR)
    scan.set_defaults(func=cmd_scan)

    brief = sub.add_parser("brief", help="scan several mints and rank them")
    brief.add_argument("--mint", action="append")
    brief.add_argument("--file")
    brief.add_argument("--limit", type=int, default=10)
    common(brief, DEFAULT_OUT_DIR)
    brief.set_defaults(func=cmd_brief)

    scout = sub.add_parser("scout", help="scan the newest Solana pools")
    scout.add_argument("--limit", type=int, default=3)
    common(scout, DEFAULT_OUT_DIR)
    scout.set_defaults(func=cmd_scout)

    serve_cmd = sub.add_parser("serve", help="run the read-only web demo")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8765)
    serve_cmd.add_argument("--fixtures", default=None, help="recorded scenario the demo replays (default: bundled)")
    serve_cmd.add_argument("--allow-live", action="store_true", help="allow scans against the real APIs")
    serve_cmd.set_defaults(func=cmd_serve)

    doctor = sub.add_parser("doctor", help="show configuration and provider reachability")
    doctor.add_argument("--fixtures", default=None)
    doctor.set_defaults(func=cmd_doctor)

    backtest = sub.add_parser("backtest", help="score the recorded case file with the same rules")
    backtest.add_argument("--cases", default=None)
    backtest.add_argument("--out", default=None)
    backtest.set_defaults(func=cmd_backtest)

    demo = sub.add_parser("demo", help="replay the bundled offline scenario")
    demo.add_argument("--fixtures", default=None)
    demo.add_argument("--mint", action="append")
    demo.add_argument("--out-dir", default="demo_output")
    demo.add_argument("--strict", action="store_true", help="exit 3 if the grounding check finds a problem")
    demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FixtureMissing as exc:
        print(f"replay error: {exc}", file=sys.stderr)
        return 1
    except SentinelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
