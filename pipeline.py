"""PDF parsing and chunking.

Each page is read with PyMuPDF, a section heading is detected from the page's
text blocks, and long pages are split into overlapping chunks small enough to
embed and cite precisely.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pymupdf

MAX_PAGES = 40
CHUNK_CHARS = 1400
OVERLAP_CHARS = 200
HEADING_PREFIXES = ("chapter", "section", "appendix", "part", "annex")


class PdfError(ValueError):
    """The file could not be read as a usable PDF."""


@dataclass
class Chunk:
    index: int
    page_number: int
    section: str
    text: str


def _looks_like_heading(line: str) -> bool:
    if not 3 <= len(line) <= 80 or line.endswith((".", ",", ";", ":")):
        return False
    return bool(line.isupper() or re.match(r"^\d+(\.\d+)*[.)]?\s+\S", line)
                or line.lower().startswith(HEADING_PREFIXES))


PAGE_NUMBER_RE = re.compile(r"^(p(age)?\.?\s*)?\d{1,4}(\s*(/|of)\s*\d+)?$", re.I)


@dataclass
class Line:
    text: str
    size: float
    x: float
    y: float


def _page_lines(page: "pymupdf.Page") -> list[Line]:
    """Each visual line with its font size and position, in reading order."""
    out: list[Line] = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if spans:
                text = re.sub(r"\s+", " ", " ".join(s["text"].strip() for s in spans))
                out.append(Line(text, max(s["size"] for s in spans), line["bbox"][0], line["bbox"][1]))
    return out


def _page_text(lines: list[Line], skip: set[str]) -> str:
    """Rebuild page text row by row, so table cells on one baseline stay on one line."""
    rows: list[list[Line]] = []
    for line in sorted((l for l in lines if l.text not in skip and not PAGE_NUMBER_RE.match(l.text)),
                       key=lambda l: (l.y, l.x)):
        if rows and abs(rows[-1][0].y - line.y) < 3:
            rows[-1].append(line)
        else:
            rows.append([line])
    return "\n".join(" | ".join(l.text for l in sorted(row, key=lambda l: l.x)) for row in rows)


def _repeated(pages: list[list[Line]]) -> set[str]:
    """Lines that appear on most pages: running headers and footers."""
    counts: dict[str, int] = {}
    for lines in pages:
        for text in {l.text for l in lines}:
            counts[text] = counts.get(text, 0) + 1
    return {t for t, n in counts.items() if len(pages) > 2 and n > len(pages) / 2}


def _headings(pages: list[list[Line]], skip: set[str]) -> list[str | None]:
    """Pick each page's heading: its largest-font line, if clearly larger than body text."""
    sizes = [l.size for lines in pages for l in lines for _ in l.text]
    if not sizes:
        return [None] * len(pages)
    body = sorted(sizes)[len(sizes) // 2]
    result: list[str | None] = []
    for lines in pages:
        usable = [(i, l) for i, l in enumerate(lines) if l.text not in skip and not PAGE_NUMBER_RE.match(l.text)]
        candidates = [(l.size, -i, l.text) for i, l in usable if l.size >= body * 1.25 and 3 <= len(l.text) <= 80]
        if not candidates:
            candidates = [(0.0, -i, l.text) for i, l in usable if _looks_like_heading(l.text)][:1]
        result.append(max(candidates)[2] if candidates else None)
    return result


def _split(text: str) -> list[str]:
    """Split text into ~CHUNK_CHARS pieces, preferring paragraph and sentence breaks."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= CHUNK_CHARS:
        return [text] if text else []
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_CHARS, len(text))
        if end < len(text):
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("\n"))
            if cut > CHUNK_CHARS // 2:
                end = start + cut + 1
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - OVERLAP_CHARS, start + 1)
    return [p for p in pieces if p]


def parse_pdf(data: bytes) -> tuple[int, list[Chunk]]:
    """Return (page_count, chunks) for a PDF given as bytes."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several error types
        raise PdfError("This file isn't a readable PDF.") from exc
    if doc.needs_pass:
        raise PdfError("This PDF is password-protected.")
    if len(doc) > MAX_PAGES:
        raise PdfError(f"This PDF has {len(doc)} pages; the limit is {MAX_PAGES}.")

    pages = [_page_lines(page) for page in doc]
    skip = _repeated(pages)
    chunks: list[Chunk] = []
    section = "Introduction"
    for page_index, (lines, heading) in enumerate(zip(pages, _headings(pages, skip))):
        section = heading or section
        for piece in _split(_page_text(lines, skip)):
            chunks.append(Chunk(len(chunks), page_index + 1, section, piece))
    page_count = len(doc)
    doc.close()
    if not chunks:
        raise PdfError("No selectable text found. Scanned PDFs need OCR first.")
    return page_count, chunks
