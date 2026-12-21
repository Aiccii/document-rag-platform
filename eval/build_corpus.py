"""Builds the small made-up set of documents used by the easy test (eval/corpus/).

It makes four files, one of each type: PDF, Word, PowerPoint and HTML. Everything in them is
invented, so a model cannot know it from training. If an answer is right, it must have come
from the documents.

Run: python eval/build_corpus.py"""

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docx import Document  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.util import Inches  # noqa: E402

from tests.samples import make_pdf  # noqa: E402

CORPUS_DIR = Path(__file__).resolve().parent / "corpus"

HANDBOOK_PAGES = [
    "Leave policy\n"
    "Full-time employees receive 25 vacation days per year.\n"
    "Up to 5 unused days can be carried over to the next year.\n"
    "Sick leave is paid in full for the first 30 days.",
    "Remote work\n"
    "Employees may work remotely up to 3 days per week.\n"
    "Working from another country is limited to 20 days per year and needs manager approval.\n"
    "The company pays a one-time home office allowance of 300 euros.",
    "Expenses\n"
    "Meals while traveling are reimbursed up to 35 euros per day.\n"
    "Travel costs above 500 euros need approval from the department head before booking.\n"
    "Expense reports must be submitted within 30 days.",
    "Security\n"
    "Passwords must be changed every 90 days.\n"
    "Security incidents must be reported within 24 hours to the security desk.\n"
    "Company laptops must use full disk encryption.",
]

FAQ_HTML = """<html><head><title>Support FAQ</title></head><body>
<nav>Home | Products | Contact</nav>
<h1>Support FAQ</h1><p>Answers to the questions we hear most often.</p>
<h2>Returns</h2><p>Unopened products can be returned within 30 days of delivery. Opened products cannot be returned.</p>
<h2>Support hours</h2><p>Support is available Monday to Friday from 08:00 to 18:00 CET.</p>
<h2>Shipping</h2><p>Standard shipping takes 3 to 5 working days. Express shipping costs 15 euros.</p>
</body></html>"""


def build_guide() -> bytes:
    """Make the Word file (a fake product guide) and return its bytes."""
    d = Document()
    d.add_heading("Voltix Home Battery Guide", level=0)
    d.add_paragraph("The Voltix 10 is a home battery with 10 kWh of usable capacity. It is designed for solar installations.")
    d.add_heading("Installation", level=1)
    d.add_paragraph(
        "Installation must be performed by a certified installer. The unit requires firmware version 4.2 "
        "or higher. The wall mount supports a weight of up to 120 kg."
    )
    d.add_heading("Pricing", level=1)
    d.add_paragraph("The Basic plan costs 49 euros per month and the Pro plan costs 129 euros per month.")
    t = d.add_table(rows=3, cols=3)
    rows = [("Plan", "Monthly price", "Includes"), ("Basic", "49", "Monitoring app"),
            ("Pro", "129", "Monitoring app, priority support, remote diagnostics")]
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            t.cell(r, c).text = val
    d.add_heading("Warranty", level=1)
    d.add_paragraph(
        "The Voltix 10 comes with a 3 year warranty. The battery cells are guaranteed to keep "
        "80 percent capacity for 10 years."
    )
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def build_roadmap() -> bytes:
    """Make the PowerPoint file (a fake roadmap) and return its bytes."""
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Q3 Roadmap"
    s.placeholders[1].text = "Planning overview for the third quarter."
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Launch Schedule"
    s.placeholders[1].text = "Voltix 2 launch date: 14 October 2026.\nPilot customers receive units from 1 September."
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Hiring Plan"
    s.placeholders[1].text = "Six new engineers will be hired in Q3.\nTwo data analysts will be hired in Q4."
    s.notes_slide.notes_text_frame.text = "Budget approved: 2.4 million euros."
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Regional Rollout"
    table = s.shapes.add_table(4, 2, Inches(1), Inches(2), Inches(6), Inches(2)).table
    for r, (region, month) in enumerate([("Region", "Start"), ("Benelux", "October"),
                                         ("Germany", "November"), ("France", "December")]):
        table.cell(r, 0).text, table.cell(r, 1).text = region, month
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def build(target: Path = CORPUS_DIR) -> Path:
    """Write all four files into the folder and return the folder."""
    target.mkdir(parents=True, exist_ok=True)
    (target / "employee_handbook.pdf").write_bytes(make_pdf(HANDBOOK_PAGES))
    (target / "product_guide.docx").write_bytes(build_guide())
    (target / "q3_roadmap.pptx").write_bytes(build_roadmap())
    (target / "support_faq.html").write_text(FAQ_HTML, encoding="utf-8")
    return target


if __name__ == "__main__":
    print(f"Corpus written to {build()}")
