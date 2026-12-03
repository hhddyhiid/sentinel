"""Render the demo page to PNG for the README and the submission.

The HTML is exactly what ``python3 -m sentinel serve`` sends; PyMuPDF's HTML
engine rasterises it offline, so the images can be regenerated in CI without a
browser.  Usage::

    python3 scripts/render_screens.py            # writes docs/assets/*.png
    python3 scripts/render_screens.py --dpi 110

The scan clock is frozen at the timestamp recorded in ``demo_output/`` so the
screenshots and the committed memos show the same run.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timezone

import pymupdf as fitz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sentinel.cli import build_agent  # noqa: E402
from sentinel.config import Settings  # noqa: E402
from sentinel.html import render_landing, render_report  # noqa: E402
from sentinel.transport import FixtureTransport  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(REPO, "fixtures", "demo-long-tail.json")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
PQC = "GXi5vVWp8p2YZWSvXmYbDBF8ffd3JdT7KjL83YQnpump"
PAGE = fitz.Rect(0, 0, 980, 1400)
DEMO_OUT = os.path.join(REPO, "demo_output")


def recorded_clock() -> datetime:
    """Reuse the timestamp of the committed demo output when there is one."""
    for name in ("bonk-DezXAZ.md",):
        path = os.path.join(DEMO_OUT, name)
        if os.path.exists(path):
            match = re.search(r"Scanned (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z", open(path, encoding="utf-8").read())
            if match:
                return datetime.fromisoformat(match.group(1)).replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc).replace(microsecond=0)


def html_to_pdf(html: str, path: str, rect: "fitz.Rect | None" = None) -> int:
    rect = rect or PAGE
    story = fitz.Story(html=html)
    writer = fitz.DocumentWriter(path)
    more, pages = 1, 0
    while more and pages < 12:
        device = writer.begin_page(rect)
        more, _ = story.place(rect)
        story.draw(device)
        writer.end_page()
        pages += 1
    writer.close()
    return pages


def page_with(pdf_path: str, text: str, default: int = 0) -> int:
    doc = fitz.open(pdf_path)
    for index in range(doc.page_count):
        if doc[index].search_for(text):
            return index
    return default


def export_section(pdf_path: str, text: str, out: str, dpi: int, height: int = 1180) -> str:
    """Crop a page starting at a heading, so the image reads as one screen."""
    doc = fitz.open(pdf_path)
    for index in range(doc.page_count):
        hits = doc[index].search_for(text)
        if hits:
            page = doc[index]
            top = max(0.0, hits[0].y0 - 14)
            clip = fitz.Rect(0, top, page.rect.width, min(page.rect.height, top + height))
            pix = page.get_pixmap(dpi=dpi, clip=clip)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            pix.save(out)
            return out
    return export(pdf_path, 0, out, dpi)


def export_between(pdf_path: str, start: str, end: str, out: str, dpi: int) -> str:
    """Crop from one heading to the next, so a section is never cut mid-row."""
    doc = fitz.open(pdf_path)
    for index in range(doc.page_count):
        page = doc[index]
        starts = page.search_for(start)
        if not starts:
            continue
        top = max(0.0, starts[0].y0 - 14)
        ends = [rect.y0 for rect in page.search_for(end) if rect.y0 > top + 20]
        bottom = min(ends[0] - 18, page.rect.height) if ends else page.rect.height
        pix = page.get_pixmap(dpi=dpi, clip=fitz.Rect(0, top, page.rect.width, bottom))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        pix.save(out)
        return out
    return export(pdf_path, 0, out, dpi)


def export_top(pdf_path: str, out: str, dpi: int, height: float) -> str:
    doc = fitz.open(pdf_path)
    page = doc[0]
    pix = page.get_pixmap(dpi=dpi, clip=fitz.Rect(0, 0, page.rect.width, min(height, page.rect.height)))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    pix.save(out)
    return out


def export(pdf_path: str, index: int, out: str, dpi: int) -> str:
    doc = fitz.open(pdf_path)
    pix = doc[min(index, doc.page_count - 1)].get_pixmap(dpi=dpi)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    pix.save(out)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dpi", type=int, default=120)
    parser.add_argument("--out-dir", default=os.path.join(REPO, "docs", "assets"))
    args = parser.parse_args(argv)

    clock = recorded_clock()
    settings = Settings.from_env()
    agent = build_agent(settings, FixtureTransport.from_file(FIXTURE), clock=lambda: clock)
    bonk = agent.scan(BONK)
    pqc = agent.scan(PQC)

    tmp = os.path.join(args.out_dir, ".render")
    os.makedirs(tmp, exist_ok=True)

    produced = []
    landing_pdf = os.path.join(tmp, "home.pdf")
    html_to_pdf(render_landing([bonk, pqc], "demo-long-tail.json", False), landing_pdf)
    produced.append(export_top(landing_pdf, os.path.join(args.out_dir, "ui-home.png"), args.dpi, height=700))

    bonk_pdf = os.path.join(tmp, "bonk.pdf")
    html_to_pdf(render_report(bonk, "demo"), bonk_pdf)
    produced.append(export(bonk_pdf, 0, os.path.join(args.out_dir, "ui-report-bonk.png"), args.dpi))
    produced.append(export_section(bonk_pdf, "Evidence ledger", os.path.join(args.out_dir, "ui-ledger.png"), args.dpi))

    pqc_pdf = os.path.join(tmp, "pqc.pdf")
    html_to_pdf(render_report(pqc, "demo"), pqc_pdf)
    produced.append(export(pqc_pdf, 0, os.path.join(args.out_dir, "ui-report-pqc.png"), args.dpi))

    pqc_tall = os.path.join(tmp, "pqc-tall.pdf")
    html_to_pdf(render_report(pqc, "demo"), pqc_tall, rect=fitz.Rect(0, 0, 980, 2000))
    produced.append(export_between(pqc_tall, "Flags", "Run log", os.path.join(args.out_dir, "ui-gaps.png"), args.dpi))

    for path in produced:
        print(f"wrote {os.path.relpath(path, REPO)}")
    print(f"clock frozen at {clock.isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
