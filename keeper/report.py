"""Paginated local inventory."""

import io
from datetime import date
from pathlib import Path

import reportlab
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONTS = Path(reportlab.__file__).parent / "fonts"
for face, file in [("Body", "Vera.ttf"), ("Bold", "VeraBd.ttf")]:
    pdfmetrics.registerFont(TTFont(face, str(FONTS / file)))


def inventory(title, mods, links=None, status="none"):
    links = links or {}
    targets = [links.get(m["id"].casefold()) if m.get("id") else None for m in mods]
    linked = sum(bool(url) for url in targets)
    out = io.BytesIO()
    pdf = Canvas(out, pagesize=A4)
    pdf.setTitle("Installed mods | " + title)
    pdf.setAuthor("StoryKeeper")
    w, h = A4
    ink = "#192f2a"
    muted = "#586862"
    accent = "#ac4827"
    teal = "#09665b"
    if status == "offline":
        legend = "ModDB unavailable    /    No cached links. Export again when online."
    elif linked:
        legend = f"ModDB    /    Click an underlined name to open its project page    /    {linked} of {len(mods)} linked"
    else:
        legend = "ModDB    /    No matching project pages"
    if status == "stale":
        legend += "    /    Cached catalog"

    def rect(x, y, width, height, color):
        pdf.setFillColor(HexColor(color))
        pdf.rect(x, h - y - height, width, height, stroke=0, fill=1)

    def line(x, y, label, size=9, color=ink, bold=False, width=450):
        face = "Bold" if bold else "Body"
        v = " ".join(str(label).split())[:300]
        measured = pdfmetrics.stringWidth(v, face, size)
        if measured > width:
            size = max(min(size, 7.6), size * width / measured - 0.02)
        if pdfmetrics.stringWidth(v, face, size) > width:
            while v and pdfmetrics.stringWidth(v + "…", face, size) > width:
                v = v[:-1]
            v += "…"
        pdf.setFillColor(HexColor(color))
        pdf.setFont(face, size)
        pdf.drawString(x, h - y, v)
        return pdfmetrics.stringWidth(v, face, size)

    pages = max(1, (len(mods) + 18) // 19)
    for n in range(pages):
        rect(0, 0, w, 7, ink)
        rect(36, 33, 10, 10, accent)
        line(53, 42, "STORYKEEPER   /   SERVER INVENTORY", 9, ink, True)
        line(452, 42, date.today().strftime("%d %b %Y"), 9, muted)
        line(36, 81, "Installed mods", 25, ink, True)
        line(36, 104, title, 11, muted, False, 415)
        line(470, 104, f"{len(mods)} files", 11, accent, True, 87)
        rect(36, 124, w - 72, 24, ink)
        for x, t in [
            (44, "#"),
            (73, "MOD   /   IDENTIFIER"),
            (292, "VERSION"),
            (370, "SIDE"),
            (441, "AUTHOR"),
        ]:
            line(x, 140, t, 8, "#ffffff", True)
        for j, m in enumerate(mods[n * 19 : (n + 1) * 19]):
            y = 149 + j * 33
            if j % 2 == 0:
                rect(36, y, w - 72, 33, "#f1f5f1")
            line(44, y + 20, n * 19 + j + 1, 8, muted)
            url = targets[n * 19 + j]
            width = line(73, y + 14, m["name"], 9, teal if url else ink, True, 208)
            if url:
                rect(73, y + 16, width, 0.45, teal)
                pdf.linkURL(url, (72, h - y - 18, 74 + width, h - y - 3), thickness=0)
            line(73, y + 26, m["id"] or m["file"], 7.4, muted, False, 208)
            for x, k, width in [(292, "version", 73), (370, "side", 64)]:
                line(x, y + 20, m.get(k) or "—", 8, ink, False, width)
            author = m.get("author") or "—"
            if pdfmetrics.stringWidth(author, "Body", 8) > 114 and ", " in author:
                pieces = author.split(", ")
                split = min(
                    range(1, len(pieces)),
                    key=lambda i: abs(
                        len(", ".join(pieces[:i])) - len(", ".join(pieces[i:]))
                    ),
                )
                line(441, y + 14, ", ".join(pieces[:split]) + ",", 8, ink, False, 114)
                line(441, y + 25, ", ".join(pieces[split:]), 8, ink, False, 114)
            else:
                line(441, y + 20, author, 8, ink, False, 114)
        if not mods:
            line(44, 179, "No installed mod files.", 10, muted)
        rect(36, 790, w - 72, 1, "#d6dfdb")
        line(36, 810, legend, 8, muted, width=439)
        line(486, 810, f"Page {n + 1} of {pages}", 8, ink, True)
        pdf.showPage()
    pdf.save()
    return out.getvalue()
