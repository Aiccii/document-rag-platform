"""Builds one sample file per supported type in memory (no binary fixtures in the repo)."""

import io

from docx import Document
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter


def make_pdf(pages: list[str]) -> bytes:
    """Minimal valid PDF; each page is a string, newlines start a new line."""
    objs: list[bytes] = []
    n = len(pages)
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    font_id = 3 + 2 * n
    for i, text in enumerate(pages):
        content_id = 4 + 2 * i
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        lines = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in text.split("\n")]
        body = " T* ".join(f"({ln}) Tj" for ln in lines)
        stream = f"BT /F1 11 Tf 14 TL 72 720 Td {body} ET".encode()
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def make_blank_pdf() -> bytes:
    w = PdfWriter()
    w.add_blank_page(612, 792)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def make_docx() -> bytes:
    d = Document()
    d.add_paragraph("Preamble text before any heading.")
    d.add_heading("Introduction", level=1)
    d.add_paragraph("Alpha introduces the project.")
    d.add_heading("Pricing", level=1)
    d.add_paragraph("The subscription costs 42 euros per month.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Plan", "Price"
    t.cell(1, 0).text, t.cell(1, 1).text = "Basic", "42"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def make_pptx() -> bytes:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])  # title + content
    s1.shapes.title.text = "Roadmap"
    s1.placeholders[1].text = "Launch planned for Q3."
    s2 = prs.slides.add_slide(prs.slide_layouts[5])  # title only
    s2.shapes.title.text = "Team"
    box = s2.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
    box.text_frame.text = "Three engineers and one designer."
    s2.notes_slide.notes_text_frame.text = "Mention hiring plans."
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


HTML = b"""<html><head><title>x</title><script>var secret = 1;</script></head><body>
<nav>Home | About</nav>
<p>Intro paragraph with <b>bold</b> text.</p>
<h1>Installation</h1><p>Run the installer.</p><ul><li>Step one</li><li>Step two</li></ul>
<h2>Configuration</h2><p>Set the <code>API_KEY</code> variable.</p>
</body></html>"""
