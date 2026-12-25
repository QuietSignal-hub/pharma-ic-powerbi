"""
Phase 7: render docs/insights_memo.md as a one-page consulting-style PDF (docs/insights_memo.pdf).

The Markdown file is the source of truth; this script handles the small subset of Markdown the memo uses
(headings, paragraphs, numbered and bulleted lists, one table, **bold** and *italic*).

Run from repo root:  .venv/bin/python scripts/07_memo_pdf.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (HRFlowable, KeepTogether, ListFlowable, ListItem, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "docs" / "insights_memo.md", ROOT / "docs" / "insights_memo.pdf"

BLUE, INK, INK2, RULE, BAND = (colors.HexColor(h) for h in ("#257de0", "#191919", "#555555", "#d9d9d9", "#f2f6fc"))

FONT, BOLD, ITAL = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
SUPP = Path("/System/Library/Fonts/Supplemental")
if (SUPP / "Arial.ttf").exists():
    pdfmetrics.registerFont(TTFont("Arial", str(SUPP / "Arial.ttf")))
    pdfmetrics.registerFont(TTFont("Arial-Bold", str(SUPP / "Arial Bold.ttf")))
    pdfmetrics.registerFont(TTFont("Arial-Italic", str(SUPP / "Arial Italic.ttf")))
    pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic")
    FONT, BOLD, ITAL = "Arial", "Arial-Bold", "Arial-Italic"

BASE = 9.2
st = {
    "title": ParagraphStyle("t", fontName=BOLD, fontSize=14.5, leading=17, textColor=INK, spaceAfter=3),
    "meta": ParagraphStyle("m", fontName=FONT, fontSize=BASE - 0.4, leading=BASE + 2, textColor=INK2, spaceAfter=1),
    "note": ParagraphStyle("n", fontName=ITAL, fontSize=BASE - 1.4, leading=BASE + 0.8, textColor=INK2, spaceAfter=2),
    "h2": ParagraphStyle("h", fontName=BOLD, fontSize=10, leading=12, textColor=BLUE, spaceBefore=6, spaceAfter=2),
    "body": ParagraphStyle("b", fontName=FONT, fontSize=BASE, leading=BASE + 2.4, textColor=INK, alignment=TA_LEFT),
    "cell": ParagraphStyle("c", fontName=FONT, fontSize=BASE - 0.9, leading=BASE + 1.2, textColor=INK),
    "head": ParagraphStyle("hd", fontName=BOLD, fontSize=BASE - 0.9, leading=BASE + 1.2, textColor=colors.white),
}


def inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<i>\1</i>", text)


def blocks(md: str):
    """Yield (kind, payload) blocks from the memo Markdown."""
    lines, i = md.splitlines(), 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("# "):
            yield "title", ln[2:].strip()
        elif ln.startswith("## "):
            yield "h2", ln[3:].strip()
        elif ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            yield "table", rows
            continue
        elif re.match(r"^(\d+\.|-) ", ln):
            ordered, items = ln[0].isdigit(), []
            while i < len(lines) and (re.match(r"^(\d+\.|-) ", lines[i]) or lines[i].startswith("  ")):
                if re.match(r"^(\d+\.|-) ", lines[i]):
                    items.append(re.sub(r"^(\d+\.|-) ", "", lines[i]).strip())
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            yield ("ol" if ordered else "ul"), items
            continue
        else:
            para = [ln.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||\d+\. |- )", lines[i]):
                para.append(lines[i].strip())
                i += 1
            text = " ".join(para)
            yield ("note" if text.startswith("*") and text.endswith("*") else
                   "meta" if text.startswith("**To:**") else "p"), text
            continue
        i += 1


def build() -> int:
    story = []
    for kind, val in blocks(SRC.read_text(encoding="utf-8")):
        if kind == "title":
            story.append(Paragraph(inline(val), st["title"]))
        elif kind == "meta":
            story.append(Paragraph(inline(val), st["meta"]))
        elif kind == "note":
            story += [Paragraph(inline(val.strip("*")), st["note"]),
                      HRFlowable(width="100%", thickness=0.8, color=RULE, spaceBefore=2, spaceAfter=1)]
        elif kind == "h2":
            story.append(Paragraph(inline(val), st["h2"]))
        elif kind == "p":
            story.append(Paragraph(inline(val), st["body"]))
        elif kind in ("ol", "ul"):
            items = [ListItem(Paragraph(inline(t), st["body"]), leftIndent=12) for t in val]
            story.append(ListFlowable(items, bulletType="1" if kind == "ol" else "bullet", start="1" if kind == "ol" else None,
                                      bulletFontName=BOLD if kind == "ol" else FONT, bulletFontSize=BASE,
                                      leftIndent=12, bulletColor=BLUE, spaceBefore=0))
        elif kind == "table":
            data = [[Paragraph(inline(c), st["head"]) for c in val[0]]]
            data += [[Paragraph(inline(c), st["cell"]) for c in r] for r in val[1:]]
            w = 7.4 * inch
            t = Table(data, colWidths=[w * f for f in (0.17, 0.22, 0.31, 0.30)], repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), BLUE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BAND]),
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
                ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story += [Spacer(1, 2), KeepTogether(t), Spacer(1, 3)]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 6.8)
        canvas.setFillColor(INK2)
        canvas.drawString(0.55 * inch, 0.38 * inch,
                          "Pharma Sales IC Analytics · github.com/QuietSignal-hub/pharma-ic-powerbi · "
                          "Figures from scripts/04_calc_payouts.py on 2024 data")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(OUT), pagesize=letter, leftMargin=0.55 * inch, rightMargin=0.55 * inch,
                            topMargin=0.5 * inch, bottomMargin=0.55 * inch, title="2024 IC plan review and 2025 recommendation",
                            author="Sales Operations & IC Analytics", subject="Respivra incentive plan")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    pages = len(PdfReader(str(OUT)).pages)
    print(f"Wrote {OUT.relative_to(ROOT)}: {pages} page(s)")
    return 0 if pages == 1 else 1


if __name__ == "__main__":
    sys.exit(build())
