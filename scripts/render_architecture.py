"""Draw docs/assets/architecture.png with PyMuPDF shapes.

The same diagram exists as Mermaid in docs/ARCHITECTURE.md (GitHub renders it);
this raster is for the README header and the submission gallery, where a Mermaid
block would not render.

    python3 scripts/render_architecture.py
"""

from __future__ import annotations

import os

import pymupdf as fitz

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "docs", "assets", "architecture.png")

W, H = 1500, 800
INK = (0.06, 0.09, 0.16)
MUTED = (0.35, 0.42, 0.51)
TEAL = (0.06, 0.46, 0.43)
PANEL = (0.97, 0.98, 0.99)
LINE = (0.80, 0.85, 0.89)
AMBER = (0.63, 0.38, 0.04)
RED = (0.72, 0.11, 0.11)


def box(page, rect, title, lines, accent=TEAL, fill=(1, 1, 1)):
    page.draw_rect(rect, color=accent, fill=fill, width=1.1, radius=0.03)
    page.draw_rect(fitz.Rect(rect.x0, rect.y0, rect.x0 + 5, rect.y1), color=None, fill=accent)
    page.insert_text((rect.x0 + 16, rect.y0 + 22), title, fontname="hebo", fontsize=11.5, color=INK)
    y = rect.y0 + 40
    for line in lines:
        page.insert_text((rect.x0 + 16, y), line, fontname="helv", fontsize=9.2, color=MUTED)
        y += 13


def arrow(page, start, end, color=MUTED, label="", dashed=False):
    page.draw_line(start, end, color=color, width=1.2, dashes="[3 3] 0" if dashed else None)
    # arrow head
    import math

    angle = math.atan2(end.y - start.y, end.x - start.x)
    size = 7
    for offset in (0.45, -0.45):
        page.draw_line(
            end,
            fitz.Point(end.x - size * math.cos(angle - offset), end.y - size * math.sin(angle - offset)),
            color=color,
            width=1.2,
        )
    if label:
        page.insert_text((start.x + 6, start.y - 6), label, fontname="helv", fontsize=8.5, color=color)


def render() -> str:
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    page.draw_rect(fitz.Rect(0, 0, W, H), color=None, fill=(0.99, 0.99, 1))

    page.insert_text((40, 46), "SENTINEL", fontname="hebo", fontsize=20, color=INK)
    page.insert_text((40, 66), "one fixed pipeline: sources -> evidence ledger -> rules -> memo", fontname="helv", fontsize=10.5, color=MUTED)

    # Sources
    page.insert_text((44, 108), "SOURCES  (read-only, no key required)", fontname="hebo", fontsize=9.5, color=TEAL)
    box(page, fitz.Rect(40, 120, 330, 196), "Coingecko REST v3", ["/coins/{platform}/contract/{address}", "/coins/{id}   /coins/{id}/market_chart"])
    box(page, fitz.Rect(40, 208, 330, 284), "Coingecko onchain API", ["total reserve, holder count", "pools: reserve, age, buys/sells, volume"])
    box(page, fitz.Rect(40, 296, 330, 372), "GeckoTerminal (fallback)", ["same pool facts, public plan", "used when the onchain call is 401"])
    box(page, fitz.Rect(40, 384, 330, 460), "Solana JSON-RPC", ["getAccountInfo (mint, freeze)", "getTokenSupply  getTokenLargestAccounts"])

    # Transport
    page.insert_text((374, 108), "TRANSPORT", fontname="hebo", fontsize=9.5, color=TEAL)
    box(page, fitz.Rect(370, 120, 620, 190), "RequestsTransport", ["retry + Retry-After", "429 vs 5xx kept apart"])
    box(page, fitz.Rect(370, 200, 620, 270), "FixtureTransport", ["replays a recorded run", "offline demo + every test"])
    box(page, fitz.Rect(370, 280, 620, 350), "RecordingTransport", ["writes a scenario", "while it runs"])

    # Agent
    page.insert_text((664, 108), "AGENT  (fixed 8 steps, no model in the loop)", fontname="hebo", fontsize=9.5, color=TEAL)
    box(page, fitz.Rect(660, 120, 940, 184), "1-2  resolve + market", ["contract -> coin id, price, cap, volume", "7d change recomputed from the chart"])
    box(page, fitz.Rect(660, 194, 940, 258), "3-4  onchain token + pools", ["deepest pool, age, flow, DEX volume", "reserve reconciled, disagreement flagged"])
    box(page, fitz.Rect(660, 268, 940, 332), "5-6  mint + holders", ["authorities, supply, decimals", "top-10 share of supply"])
    box(page, fitz.Rect(660, 342, 940, 406), "7-8  risk + render", ["R001-R015 over normalised facts", "verdict generated from the findings"])

    # Ledger
    page.insert_text((976, 108), "EVIDENCE LEDGER", fontname="hebo", fontsize=9.5, color=TEAL)
    box(page, fitz.Rect(972, 120, 1210, 406), "value + source + endpoint + as_of + url", [
        "E1  Indexed by Coingecko   yes",
        "E8  24h volume (all venues)  $18.94M",
        "E17 Reserve, deepest pool   $215.46K",
        "E28 Top-10 accounts   unavailable",
        "      (RateLimited)",
        "",
        "renderer may only call",
        "ledger.display(key), and that",
        "string always carries [En].",
        "",
        "a missing value keeps its",
        "reason; it is never a zero.",
    ], accent=(0.45, 0.36, 0.75))

    # Outputs
    page.insert_text((1248, 108), "OUTPUTS", fontname="hebo", fontsize=9.5, color=TEAL)
    box(page, fitz.Rect(1244, 120, 1460, 176), "memo.md", ["markdown, one per mint"])
    box(page, fitz.Rect(1244, 186, 1460, 242), "scan --json", ["the whole ledger"])
    box(page, fitz.Rect(1244, 252, 1460, 308), "web page", ["serve: same report"])
    box(page, fitz.Rect(1244, 318, 1460, 374), "brief.md", ["many mints, worst first"])

    # Arrows: one bus per column keeps the diagram readable
    page.draw_line(fitz.Point(350, 158), fitz.Point(350, 422), color=MUTED, width=1.2)
    for y in (158, 246, 334, 422):
        page.draw_line(fitz.Point(330, y), fitz.Point(350, y), color=MUTED, width=1.2)
    arrow(page, fitz.Point(350, 290), fitz.Point(366, 290))

    page.draw_line(fitz.Point(640, 155), fitz.Point(640, 315), color=MUTED, width=1.2)
    for y in (155, 235, 315):
        page.draw_line(fitz.Point(620, y), fitz.Point(640, y), color=MUTED, width=1.2)
    arrow(page, fitz.Point(640, 235), fitz.Point(656, 235))

    arrow(page, fitz.Point(940, 374), fitz.Point(970, 320))
    arrow(page, fitz.Point(1210, 210), fitz.Point(1240, 150))

    # Degradation band
    band = fitz.Rect(40, 452, 1460, 542)
    page.draw_rect(band, color=(0.85, 0.80, 0.65), fill=(1, 0.99, 0.96), width=1, radius=0.02)
    page.insert_text((58, 476), "DEGRADATION LADDER  (a failure becomes a named gap, never a number)", fontname="hebo", fontsize=10, color=AMBER)
    page.insert_text((58, 500), "401 / plan refused  ->  GeckoTerminal public API, labelled as the source in the memo", fontname="helv", fontsize=9.6, color=INK)
    page.insert_text((58, 518), "429 / throttled     ->  the row says 'unavailable (RateLimited)' and the gap is listed", fontname="helv", fontsize=9.6, color=INK)
    page.insert_text((760, 500), "mint unreadable     ->  authority unknown (R012), grade capped at C", fontname="helv", fontsize=9.6, color=INK)
    page.insert_text((760, 518), "nothing readable    ->  Verdict: not rated (N/A), not a middling C", fontname="helv", fontsize=9.6, color=INK)

    # Invariants
    page.insert_text((44, 586), "TWO INVARIANTS THE TESTS ENFORCE", fontname="hebo", fontsize=9.5, color=TEAL)
    page.insert_text((44, 608), "1. No figure without a citation: memo.render_memo() can only read ledger.display(key); validate_grounding() re-checks the text and --strict exits 3.", fontname="helv", fontsize=9.6, color=INK)
    page.insert_text((44, 628), "2. No verdict that outruns the flags: medium caps at B, high at C, critical at D; a run that learned nothing is N/A.", fontname="helv", fontsize=9.6, color=INK)

    # Read-only note
    page.draw_rect(fitz.Rect(40, 652, 1460, 704), color=None, fill=(0.94, 0.96, 0.98))
    page.insert_text((58, 676), "Read-only by construction: no wallet, no signature, no key in the page. Every figure is attributed, so a provider that lies is visible rather than laundered.", fontname="helv", fontsize=9.6, color=MUTED)

    page.insert_text((40, 740), "Coingecko x Superteam - Long Tail: AI Agents with Coingecko Data - December 2026", fontname="helv", fontsize=9, color=MUTED)

    pix = page.get_pixmap(dpi=144)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    pix.save(OUT)
    return OUT


if __name__ == "__main__":
    print("wrote", os.path.relpath(render(), REPO))
