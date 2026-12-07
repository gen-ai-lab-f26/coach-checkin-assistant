"""Exports a few chosen works as a PDF (to print, email or hand to a framer, insurer or gallery)
or as a spreadsheet (CSV). The owner picks the works, which details to show, the layout, and
whether to add a cover page and a short summary under each work.

Only the owner's own confirmed facts go in: AI guesses the owner hasn't confirmed are left out,
and so are prices (LawHa doesn't keep any)."""
import csv
import io
from pathlib import Path

from fpdf import FPDF
from PIL import Image

FONTS = Path(__file__).parent / "fonts"
LAYOUTS = {"one": "One work per page", "two": "Two works per page", "grid": "Four per page (a contact sheet)"}
PAPERS = {"A4": "A4", "Letter": "US Letter"}
# what can be shown, in order; the owner ticks which ones
FIELDS = {"title": "Title", "artist": "Artist", "year": "Date", "medium": "Material", "size": "Size",
          "series": "Series", "edition": "Edition", "acquired": "Where and when I got it"}
DEFAULT_FIELDS = ["title", "artist", "year", "medium", "size"]


class _Doc(FPDF):
    def __init__(self, paper):
        super().__init__(format=paper if paper in PAPERS else "A4")
        self.add_font("Serif", "", str(FONTS / "DejaVuSerif.ttf"))
        self.add_font("Serif", "B", str(FONTS / "DejaVuSerif-Bold.ttf"))
        self.set_auto_page_break(False)
        self.set_margins(18, 18, 18)
        self.footer_text = ""

    def footer(self):
        if self.page_no() > (1 if self.has_cover else 0):
            self.set_y(-12)
            self.set_font("Serif", "", 8)
            self.set_text_color(140, 134, 128)
            self.cell(0, 6, self.footer_text, align="L")
            self.cell(0, 6, str(self.page_no()), align="R")


def _image(pdf, path, x, y, w, h):
    """Draws the photo as large as fits in the box, centred, keeping its shape."""
    try:
        with Image.open(path) as im:
            iw, ih = im.size
    except Exception:
        return y
    scale = min(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    pdf.image(str(path), x=x + (w - dw) / 2, y=y + (h - dh) / 2, w=dw, h=dh)
    return y + (h + dh) / 2


def _text_block(pdf, item, fields, x, y, w, size=11, summary=0):
    """summary: how many characters of the summary fit (0 for none)."""
    pdf.set_xy(x, y)
    title = item["facts"].get("title") or "Untitled"
    if "title" in fields:
        pdf.set_font("Serif", "B", size + 3)
        pdf.set_text_color(28, 25, 23)
        pdf.multi_cell(w, (size + 3) * 0.5, title, new_x="LEFT", new_y="NEXT")
    pdf.set_font("Serif", "", size)
    pdf.set_text_color(68, 64, 60)
    for f in fields:
        if f == "title":
            continue
        v = item["facts"].get(f)
        if v:
            pdf.multi_cell(w, size * 0.5, f"{FIELDS[f]}: {v}", new_x="LEFT", new_y="NEXT")
    text = item.get("summary") or ""
    if summary and text:
        if len(text) > summary:
            text = text[:summary].rsplit(" ", 1)[0] + "…"
        pdf.ln(2)
        pdf.set_font("Serif", "", size - 1)
        pdf.set_text_color(87, 83, 78)
        pdf.multi_cell(w, (size - 1) * 0.5, text, new_x="LEFT", new_y="NEXT")
    return pdf.get_y()


def build_pdf(items, opts) -> bytes:
    """items: [{"facts": {field: value}, "photo": Path or None, "summary": str}]
    opts: {"fields", "layout", "paper", "cover", "cover_title", "cover_subtitle", "summary"}"""
    pdf = _Doc(opts.get("paper", "A4"))
    fields = [f for f in FIELDS if f in (opts.get("fields") or DEFAULT_FIELDS)]
    pdf.has_cover = bool(opts.get("cover"))
    pdf.footer_text = (opts.get("cover_title") or "")[:80]
    W, H, M = pdf.w, pdf.h, 18
    if pdf.has_cover:
        pdf.add_page()
        first = next((i["photo"] for i in items if i.get("photo")), None)
        if first:
            _image(pdf, first, M + 20, 40, W - 2 * M - 40, H * 0.45)
        pdf.set_y(H * 0.62)
        pdf.set_font("Serif", "", 26)
        pdf.set_text_color(28, 25, 23)
        pdf.multi_cell(0, 12, opts.get("cover_title") or "My collection", align="C", new_x="LMARGIN", new_y="NEXT")
        if opts.get("cover_subtitle"):
            pdf.ln(3)
            pdf.set_font("Serif", "", 13)
            pdf.set_text_color(120, 113, 108)
            pdf.multi_cell(0, 7, opts["cover_subtitle"], align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(H - 30)
        pdf.set_font("Serif", "", 9)
        pdf.set_text_color(140, 134, 128)
        pdf.cell(0, 6, f"{len(items)} work{'s' if len(items) != 1 else ''}", align="C")
    layout = opts.get("layout") if opts.get("layout") in LAYOUTS else "one"
    summary = bool(opts.get("summary"))
    if layout == "one":
        for it in items:
            pdf.add_page()
            bottom = M
            if it.get("photo"):
                _image(pdf, it["photo"], M, M, W - 2 * M, H * 0.58)
                bottom = M + H * 0.58 + 8
            _text_block(pdf, it, fields, M, bottom, W - 2 * M, 11, 900 if summary else 0)
    elif layout == "two":
        half = (H - 2 * M) / 2
        for n, it in enumerate(items):
            if n % 2 == 0:
                pdf.add_page()
            top = M + (n % 2) * half
            pw = (W - 2 * M) * 0.5
            if it.get("photo"):
                _image(pdf, it["photo"], M, top, pw - 6, half - 10)
            _text_block(pdf, it, fields, M + pw + 4, top + 4, pw - 4, 10, 450 if summary else 0)
    else:
        cw, ch = (W - 2 * M - 8) / 2, (H - 2 * M - 8) / 2
        for n, it in enumerate(items):
            if n % 4 == 0:
                pdf.add_page()
            x = M + (n % 2) * (cw + 8)
            y = M + ((n % 4) // 2) * (ch + 8)
            if it.get("photo"):
                _image(pdf, it["photo"], x, y, cw, ch * 0.62)
            _text_block(pdf, it, fields, x, y + ch * 0.62 + 4, cw, 8, 220 if summary else 0)
    return bytes(pdf.output())


def build_csv(items, opts) -> bytes:
    fields = [f for f in FIELDS if f in (opts.get("fields") or DEFAULT_FIELDS)]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([FIELDS[f] for f in fields] + (["Summary"] if opts.get("summary") else []))
    for it in items:
        w.writerow([it["facts"].get(f, "") for f in fields] + ([it.get("summary", "")] if opts.get("summary") else []))
    return ("﻿" + out.getvalue()).encode("utf-8")      # the mark lets Excel read accents
