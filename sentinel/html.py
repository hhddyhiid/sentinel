"""The read-only demo page, rendered from a Report (never from free text).

Everything the page shows comes from the same objects the CLI prints: the
assessment, the run log and the evidence ledger.  The HTML escapes every
string it interpolates, so a token that names itself ``<script>`` is displayed,
not executed.
"""

from __future__ import annotations

import html
import re
from typing import Iterable

from .memo import CONTRACT_ROWS, MARKET_ROWS

GRADE_STYLE = {
    "A": ("#15803d", "#dcfce7"),
    "B": ("#a16207", "#fef9c3"),
    "C": ("#c2410c", "#ffedd5"),
    "D": ("#b91c1c", "#fee2e2"),
    "F": ("#7f1d1d", "#fecaca"),
    "N/A": ("#475569", "#e2e8f0"),
}

SEVERITY_STYLE = {
    "critical": ("#7f1d1d", "#fee2e2"),
    "high": ("#b91c1c", "#fee2e2"),
    "medium": ("#a16207", "#fef9c3"),
    "low": ("#0f766e", "#ccfbf1"),
    "info": ("#475569", "#e2e8f0"),
}

STATUS_STYLE = {
    "ok": ("#15803d", "#dcfce7"),
    "degraded": ("#a16207", "#fef9c3"),
    "failed": ("#b91c1c", "#fee2e2"),
    "skipped": ("#475569", "#e2e8f0"),
}

CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #f1f5f9; color: #0f172a;
       font-family: "DejaVu Sans", "Helvetica Neue", Helvetica, Arial, sans-serif;
       font-size: 14px; line-height: 1.5; }
header { background: #0f172a; color: #e2e8f0; padding: 12px 28px 14px; }
header .brand { display: block; font-size: 18px; font-weight: bold; letter-spacing: .5px; color: #ffffff; }
header .tag { display: block; color: #94a3b8; font-size: 12px; }
main { max-width: 960px; margin: 24px auto 60px; padding: 0 20px; }
h1 { font-size: 22px; margin: 0 0 6px; }
h2 { font-size: 15px; margin: 26px 0 10px; text-transform: uppercase; letter-spacing: .8px; color: #334155; }
p.lede { color: #475569; margin: 0 0 18px; }
.card { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px 20px; margin-bottom: 16px; }
.verdict { border-left: 6px solid #15803d; }
.verdict .line { font-size: 17px; margin: 6px 0 4px; }
.verdict .meta { color: #64748b; font-size: 12px; }
.badge { display: inline; padding: 3px 10px; border-radius: 4px; font-weight: bold; font-size: 12px; }
table { width: 100%; border-collapse: collapse; background: #ffffff; }
th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
th { background: #f8fafc; font-size: 12px; text-transform: uppercase; letter-spacing: .6px; color: #475569; }
td.mono, code { font-family: "DejaVu Sans Mono", Menlo, Consolas, monospace; font-size: 12px; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
ul.flags { list-style: none; margin: 0; padding: 0; }
ul.flags li { padding: 8px 0; border-bottom: 1px solid #e2e8f0; }
ul.flags li:last-child { border-bottom: 0; }
.small { font-size: 12px; color: #64748b; }
.pill { display: inline; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: bold; text-transform: uppercase; letter-spacing: .5px; }
.cite { color: #0f766e; font-family: "DejaVu Sans Mono", Menlo, monospace; font-size: 11px; }
table.verdicttable { width: 100%; }
table.verdicttable td { border: 0; padding: 4px 8px 4px 0; }
td.gcell { width: 96px; text-align: center; vertical-align: middle; font-weight: bold; font-size: 26px; border-radius: 6px; }
td.gcell .glabel { font-size: 9px; letter-spacing: 1.5px; }
td.gbody { padding-left: 14px; }
pre.memo { background: #0f172a; color: #e2e8f0; padding: 16px; border-radius: 8px; overflow-x: auto;
           font-family: "DejaVu Sans Mono", Menlo, Consolas, monospace; font-size: 11.5px; line-height: 1.45; }
form.scan { margin: 0 0 8px; }
div.field { display: inline-block; width: 58%; min-height: 20px; padding: 9px 11px; border: 1px solid #cbd5e1; border-radius: 6px; background: #ffffff; position: relative; vertical-align: middle; }
div.field .ph { color: #94a3b8; font-family: "DejaVu Sans Mono", Menlo, monospace; font-size: 13px; }
div.field input { position: relative; width: 100%; border: 0; outline: 0; background: #ffffff; font-family: "DejaVu Sans Mono", Menlo, monospace; font-size: 13px; padding: 0; margin: 0; }
button { padding: 9px 16px; border: 0; border-radius: 6px; background: #0f766e; color: #ffffff; font-weight: bold; font-size: 13px; cursor: pointer; }
.examples a { color: #0f766e; text-decoration: none; margin-right: 14px; font-size: 13px; }
footer { color: #64748b; font-size: 12px; text-align: center; padding-bottom: 30px; }
.note { background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 12px 14px; color: #475569; font-size: 13px; }
"""


ADDRESS_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


def _endpoint(path: str) -> str:
    """Collapse a base58 address in a path so the ledger table fits the page."""
    return ADDRESS_RE.sub("{address}", path or "")


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _grade_badge(grade: str) -> str:
    color, background = GRADE_STYLE.get(grade, GRADE_STYLE["N/A"])
    return f'<span class="badge" style="color:{color};background:{background}">GRADE {_e(grade)}</span>'


def _pill(text: str, palette: dict) -> str:
    color, background = palette.get(str(text).lower(), ("#475569", "#e2e8f0"))
    return f'<span class="pill" style="color:{color};background:{background}">{_e(text)}</span>'


def page(title: str, body: str) -> str:
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{_e(title)}</title>\n<style>{CSS}</style>\n</head>\n<body>\n"
        "<header><span class=\"brand\">SENTINEL</span>"
        "<span class=\"tag\">grounded due diligence for long-tail Solana tokens</span></header>\n"
        f"<main>\n{body}\n</main>\n"
        "<footer>Read-only demo. No wallet, no signature, no key ever leaves the environment. "
        "Market data by CoinGecko; pool data from the onchain API or GeckoTerminal; Solana data from a public RPC.</footer>\n"
        "</body>\n</html>\n"
    )


def _example_links(examples: Iterable) -> str:
    return " ".join(
        f'<a href="/scan?mint={_e(r.mint)}&amp;mode=demo">{_e(r.symbol)}</a>' for r in examples
    )


def render_landing(examples: Iterable, fixtures_label: str, live_enabled: bool) -> str:
    examples = list(examples)
    rows = []
    for report in examples:
        rows.append(
            "<tr>"
            f"<td><b>{_e(report.symbol)}</b></td>"
            f"<td class=\"mono\">{_e(report.mint)}</td>"
            f"<td><b style=\"color:{GRADE_STYLE.get(report.grade, GRADE_STYLE['N/A'])[0]}\">{_e(report.grade)}</b></td>"
            f"<td class=\"num\">{_e(round(report.score))}/100</td>"
            f"<td>{_e(report.assessment.summary())}</td>"
            f"<td><a href=\"/scan?mint={_e(report.mint)}&amp;mode=demo\">open</a></td>"
            "</tr>"
        )
    names = ", ".join(_e(r.symbol) for r in examples) or "none"
    if live_enabled:
        placeholder = "Solana mint address (base58, 32-44 characters)"
        live_note = (
            "<p class=\"small\">Live mode is enabled on this server: a scan calls CoinGecko, GeckoTerminal and a public Solana RPC "
            "and may take a few seconds or degrade under rate limits.</p>"
        )
        examples_line = f"<p class=\"examples\">Recorded examples ({names}): {_example_links(examples)}</p>"
    else:
        placeholder = f"Offline demo: only {names} answer here"
        live_note = (
            f"<p class=\"small\"><b>Offline demo.</b> This server replays the recorded scenario only, so it can answer "
            f"for <b>{names}</b> and nothing else: any other mint gets a page saying it is not in the recording, with the same "
            f"links. To scan an arbitrary mint, start the server with <code>--allow-live</code> or run "
            f"<code>python3 -m sentinel scan --mint &lt;address&gt;</code> in the CLI.</p>"
        )
        examples_line = (
            f"<p class=\"examples\">Recorded examples (the only mints this offline server can answer): {_example_links(examples)}</p>"
        )
    body = f"""
<h1>What do I actually know about this token?</h1>
<p class="lede">Sentinel reads the mint account, the deepest pool and the market summary, then prints a memo in which
every figure carries the request that produced it. When a source refuses or throttles, the gap is named instead of filled.</p>

<div class="card">
  <h2 style="margin-top:0">Scan a mint</h2>
  <form class="scan" method="get" action="/scan">
    <div class="field"><span class="ph">{_e(placeholder)}</span><input type="text" name="mint" aria-label="Solana mint address" placeholder="{_e(placeholder)}" spellcheck="false"></div>
    <button type="submit">Scan</button>
  </form>
  {examples_line}
  <p class="small">Scenario in use: <code>{_e(fixtures_label)}</code>.</p>
  {live_note}
</div>

<div class="card">
  <h2 style="margin-top:0">Recorded scans</h2>
  <table>
    <tr><th>Token</th><th>Mint</th><th>Grade</th><th>Risk score</th><th>Verdict</th><th></th></tr>
    {''.join(rows)}
  </table>
  <p class="small">The grade is the policy score band, capped by the worst flag; a run that learned nothing is N/A.</p>
</div>

<div class="card">
  <h2 style="margin-top:0">What a page shows</h2>
  <table>
    <tr><th>Section</th><th>Where it comes from</th></tr>
    <tr><td>Verdict</td><td>Generated from the findings, so it cannot say "no material risk flags" above a list of flags</td></tr>
    <tr><td>Market and contract tables</td><td>The evidence ledger's <code>display()</code>: value, unit and <code>[En]</code> in one string</td></tr>
    <tr><td>Flags</td><td>Deterministic rules over normalised facts; each one cites its evidence keys</td></tr>
    <tr><td>Data gaps</td><td>Missing inputs recorded with the reason, never a zero</td></tr>
    <tr><td>Run log and ledger</td><td>The pipeline steps and the full JSON audit trail, including source URL and timestamp</td></tr>
  </table>
</div>
"""
    return page("Sentinel - due diligence for long-tail Solana tokens", body)


def render_report(report, mode: str) -> str:
    ledger = report.ledger
    verdict = report.assessment.summary()
    grade_color, grade_bg = GRADE_STYLE.get(report.grade, GRADE_STYLE["N/A"])
    score = ledger.display("risk.score") if ledger.get("risk.score") else "n/a"

    flags_html = ""
    if report.assessment.actionable:
        items = []
        for finding in report.assessment.actionable:
            cites = " ".join(f"[{ledger.get(k).id}]" for k in finding.evidence_keys if ledger.get(k))
            items.append(
                f'<li>{_pill(finding.severity, SEVERITY_STYLE)} <b>{_e(finding.code)} {_e(finding.title)}</b>'
                f'<br><span class="small">{_e(finding.detail)}</span> <span class="cite">{_e(cites)}</span></li>'
            )
        flags_html = f'<ul class="flags">{"".join(items)}</ul>'
    else:
        flags_html = '<p class="note">No rule fired in this run. That is not an endorsement: it only means the checks the policy knows about came back clean.</p>'

    gaps_html = ""
    if report.assessment.gaps:
        items = []
        for gap in report.assessment.gaps:
            cites = " ".join(f"[{ledger.get(k).id}]" for k in gap.evidence_keys if ledger.get(k))
            items.append(
                f'<li><b>{_e(gap.code)} {_e(gap.title)}</b> - {_e(gap.detail)} <span class="cite">{_e(cites)}</span></li>'
            )
        gaps_html = f'<h2>Data gaps</h2><ul class="flags">{"".join(items)}</ul>'

    market_rows = []
    for label, key in MARKET_ROWS:
        entry = ledger.get(key)
        value = entry.display() if entry else "not recorded in this run"
        market_rows.append(f"<tr><td>{_e(label)}</td><td class=\"num\">{_e(value)}</td></tr>")

    contract_rows = []
    for label, key in CONTRACT_ROWS:
        entry = ledger.get(key)
        value = entry.display() if entry else "not recorded in this run"
        contract_rows.append(f"<tr><td>{_e(label)}</td><td class=\"num\">{_e(value)}</td></tr>")

    step_rows = []
    for step in report.steps:
        step_rows.append(
            "<tr>"
            f"<td>{_pill(step.status, STATUS_STYLE)}</td>"
            f"<td class=\"mono\">{_e(step.name)}</td>"
            f"<td>{_e(step.detail)}</td>"
            f"<td class=\"small\">{_e(step.source)}</td>"
            "</tr>"
        )

    evidence_rows = []
    for entry in ledger.entries:
        where = f"{entry.source} · {_endpoint(entry.endpoint)} · {entry.as_of[11:19] if len(entry.as_of) > 19 else entry.as_of}"
        evidence_rows.append(
            "<tr>"
            f"<td><span class=\"cite\">{_e(entry.id)}</span> {_e(entry.label)}</td>"
            f"<td class=\"mono\">{_e(entry.display())}</td>"
            f"<td class=\"small mono\">{_e(where)}</td>"
            "</tr>"
        )

    body = f"""
<p class="small"><a href="/">&larr; all scans</a> &nbsp;·&nbsp; mode: {_e(mode)} &nbsp;·&nbsp;
<a href="/scan.json?mint={_e(report.mint)}&amp;mode={_e(mode)}">JSON with the full ledger</a></p>

<div class="card verdict" style="border-left-color:{grade_color}">
  <table class="verdicttable">
    <tr>
      <td class="gcell" style="color:{grade_color};background:{grade_bg}"><span class="glabel">GRADE</span><br>{_e(report.grade)}</td>
      <td class="gbody">
        <div class="line"><b>{_e(report.name)} ({_e(report.symbol)})</b></div>
        <div class="line">{_e(verdict)}</div>
        <div class="meta">Risk score {_e(score)} · scanned {_e(report.generated_at)} on {_e(report.network)} · mint <span class="mono">{_e(report.mint)}</span></div>
      </td>
    </tr>
  </table>
</div>

<h2>Market snapshot</h2>
<table>{''.join(market_rows)}</table>

<h2>Contract and holders</h2>
<table>{''.join(contract_rows)}</table>

<h2>Flags</h2>
{flags_html}
{gaps_html}

<h2>Run log</h2>
<table>
  <tr><th>Status</th><th>Step</th><th>Detail</th><th>Source</th></tr>
  {''.join(step_rows)}
</table>

<h2>Evidence ledger</h2>
<table>
  <tr><th>Evidence</th><th>Value</th><th>Source · endpoint · time (UTC)</th></tr>
  {''.join(evidence_rows)}
</table>

<h2>The memo, as the CLI prints it</h2>
<pre class="memo">{_e(report.memo)}</pre>
"""
    return page(f"Sentinel - {report.symbol} ({report.mint[:6]})", body)


def render_error(message: str, detail: str = "") -> str:
    body = f"""
<h1>That scan could not run</h1>
<div class="card">
  <p>{_e(message)}</p>
  {f'<p class="small mono">{_e(detail)}</p>' if detail else ''}
  <p><a href="/">&larr; back to the scans</a></p>
</div>
"""
    return page("Sentinel - scan error", body)


def render_offline_miss(examples: Iterable, fixtures_label: str, mint: str = "") -> str:
    """A mint the recording has no answers for: say so, and show the way out."""
    examples = list(examples)
    rows = "".join(
        "<tr>"
        f"<td><b>{_e(r.symbol)}</b></td>"
        f"<td class=\"mono\">{_e(r.mint)}</td>"
        f"<td><a href=\"/scan?mint={_e(r.mint)}&amp;mode=demo\">open the memo</a></td>"
        "</tr>"
        for r in examples
    )
    body = f"""
<h1>No memo could be produced for that mint.</h1>
<div class="card">
  <p>This demo server is running <b>offline</b> against the recorded scenario <code>{_e(fixtures_label)}</code>,
  so it only has recorded answers for the mints below. {f'<span class="mono small">{_e(mint)}</span> is not one of them.' if mint else ''}</p>
  <table>
    <tr><th>Token</th><th>Mint</th><th></th></tr>
    {rows}
  </table>
  <p class="small" style="margin-top:14px"><b>To scan any other mint</b>, either restart the server with
  <code>python3 -m sentinel serve --allow-live</code>, or run
  <code>python3 -m sentinel scan --mint &lt;address&gt;</code> in the CLI. Both call the live APIs; a run takes a few
  seconds and may degrade under rate limits, in which case the memo names the source that was unavailable.</p>
  <p><a href="/">&larr; back to the scans</a></p>
</div>
"""
    return page("Sentinel - not in the recording", body)

