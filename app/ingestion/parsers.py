"""Reads uploaded files and pulls out their text, one piece per page, slide or section.

Each piece (a Segment) remembers where it came from, so we can cite it later:
  PDF         -> the real page number, starting at 1
  PPTX        -> the slide number, starting at 1
  DOCX, HTML  -> the section number (a section starts at each heading). These formats
                 have no fixed pages, so sections are the closest thing.
"""

import io
import posixpath
from typing import Callable

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.schemas import Segment

# File endings we can read.
SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".pptx", ".html", ".htm")


class ParseError(ValueError):
    """The file could not be read, or it has no text in it."""


class UnsupportedFormatError(ParseError):
    """The file type is not one we support."""


class ScannedPdfError(ParseError):
    """The PDF is a scan (a picture of text), so there is no text to read. We have no OCR yet."""


def parse_pdf(data: bytes) -> list[Segment]:
    """Read a PDF. One segment per page that has text."""
    try:
        reader = PdfReader(io.BytesIO(data))
        segments = []
        for i, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                segments.append(Segment(page_or_slide=i, section="", text=text))
    except PyPdfError as exc:
        raise ParseError(f"Could not read PDF: {exc}") from exc
    if not segments:
        # TODO: add OCR (text recognition from images) so scanned PDFs work. Not part of the first version.
        raise ScannedPdfError(
            "This PDF has no extractable text; it looks scanned. OCR is not supported yet."
        )
    return segments


def _table_lines(table: Table) -> list[str]:
    """Turn a Word table into text lines, one per row, with cells separated by \" | \"."""
    lines = []
    for row in table.rows:
        cells = [c.text.strip() for c in row.cells]
        if any(cells):
            lines.append(" | ".join(cells))
    return lines


def parse_docx(data: bytes) -> list[Segment]:
    """Read a Word file. A new segment starts at every heading."""
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:  # the library can fail in many different ways on a broken file
        raise ParseError(f"Could not read DOCX: {exc}") from exc

    sections: list[tuple[str, list[str]]] = []
    heading, lines = "", []
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style = (block.style.name if block.style is not None else "") or ""
            if style.startswith("Heading") or style == "Title":
                if heading or lines:
                    sections.append((heading, lines))
                heading, lines = text, [text]
            else:
                lines.append(text)
        elif isinstance(block, Table):
            lines.extend(_table_lines(block))
    if heading or lines:
        sections.append((heading, lines))

    return [
        Segment(page_or_slide=i, section=h, text="\n".join(ls))
        for i, (h, ls) in enumerate(sections, start=1)
    ]


def _shape_lines(shapes) -> list[str]:
    """Collect the text from the shapes on a slide, including tables and shapes grouped together."""
    lines: list[str] = []
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            lines.extend(_shape_lines(shape.shapes))
        elif getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        elif getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            text = shape.text_frame.text.strip()
            if text:
                lines.append(text)
    return lines


def parse_pptx(data: bytes) -> list[Segment]:
    """Read a PowerPoint file. One segment per slide, including its speaker notes. The slide title becomes the section."""
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"Could not read PPTX: {exc}") from exc

    segments = []
    for i, slide in enumerate(prs.slides, start=1):
        lines = _shape_lines(slide.shapes)
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"Notes: {notes}")
        if not lines:
            continue
        title = ""
        if slide.shapes.title is not None:
            title = slide.shapes.title.text_frame.text.strip()
        segments.append(Segment(page_or_slide=i, section=title, text="\n".join(lines)))
    return segments


# HTML tags that make a new block of text (a paragraph, list item, table cell...).
_BLOCK_TAGS = ["p", "li", "td", "th", "div", "pre", "blockquote", "section", "article", "dd", "dt"]
# HTML tags that start a new section.
_HEADINGS = ["h1", "h2", "h3"]


def parse_html(data: bytes) -> list[Segment]:
    """Read an HTML page. A new segment starts at each h1, h2 or h3 heading."""
    soup = BeautifulSoup(data.decode("utf-8", errors="replace"), "html.parser")
    # Remove parts that are not content: scripts, styles, menus.
    for tag in soup(["script", "style", "nav", "noscript", "template"]):
        tag.decompose()
    root = soup.body or soup

    sections: list[tuple[str, list[str]]] = []
    heading, lines = "", []
    cur_heading_el: Tag | None = None
    cur_block: Tag | None = None  # the paragraph (or similar) we are currently adding text to

    def add_text(text: str, block: Tag | None) -> None:
        """Add text to the current paragraph, or start a new line if it belongs to a different one."""
        nonlocal cur_block
        if block is not None and block is cur_block and lines:
            lines[-1] += " " + text
        else:
            lines.append(text)
        cur_block = block

    for s in root.descendants:
        if not isinstance(s, NavigableString) or isinstance(s, Comment):
            continue
        text = " ".join(str(s).split())
        if not text:
            continue
        h_el = s.find_parent(_HEADINGS)
        if h_el is not None:
            if h_el is cur_heading_el:
                heading += " " + text
                lines[0] = heading  # the heading is always the first line of its section
            else:
                if heading or lines:
                    sections.append((heading, lines))
                heading, lines = text, [text]
                cur_heading_el, cur_block = h_el, None
        else:
            add_text(text, s.find_parent(_BLOCK_TAGS))
    if heading or lines:
        sections.append((heading, lines))

    return [
        Segment(page_or_slide=i, section=h, text="\n".join(ls))
        for i, (h, ls) in enumerate(sections, start=1)
    ]


# Which parser to use for which file ending.
_PARSERS: dict[str, Callable[[bytes], list[Segment]]] = {
    ".pdf": parse_pdf,
    ".docx": parse_docx,
    ".pptx": parse_pptx,
    ".html": parse_html,
    ".htm": parse_html,
}


def parse(filename: str, data: bytes) -> list[Segment]:
    """Read any supported file. Picks the right parser from the file name's ending."""
    ext = posixpath.splitext(filename.lower())[1]
    parser = _PARSERS.get(ext)
    if parser is None:
        raise UnsupportedFormatError(
            f"Unsupported file type '{ext or filename}'. Supported: {', '.join(SUPPORTED_EXTENSIONS)}"
        )
    segments = parser(data)
    if not any(s.text.strip() for s in segments):
        raise ParseError("The document contains no extractable text.")
    return segments
