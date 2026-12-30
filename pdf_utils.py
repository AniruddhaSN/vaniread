"""PDF text extraction and sample PDF creation helpers."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import pymupdf
from pypdf import PdfReader


def _clean_page_text(raw: str) -> list[str]:
    """Convert raw PDF page text into clean paragraphs."""
    if not raw:
        return []
    # Normalize line endings and invisible BOM/nulls
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    # Fix soft-hyphenated line breaks (e.g. "trans-\nlation" -> "translation")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    # Collapse excessive blank lines into paragraph markers
    blocks = re.split(r"\n\s*\n+", text)
    paragraphs: list[str] = []
    for block in blocks:
        # Join single line breaks within a paragraph cleanly
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        joined = " ".join(lines)
        # Collapse multiple spaces
        joined = re.sub(r"[ \t]+", " ", joined).strip()
        if joined:
            paragraphs.append(joined)
    return paragraphs


def extract_pdf_pages(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """Extract structured page paragraphs from PDF bytes.

    Tries PyMuPDF first (best Unicode & Indic layout handling), falls back to pypdf.
    """
    pages: list[dict[str, Any]] = []

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            for idx, page in enumerate(doc):
                blocks = page.get_text("blocks") or []
                # Keep only text blocks (type == 0) sorted top-to-bottom, left-to-right
                text_blocks = sorted(
                    [b for b in blocks if len(b) >= 7 and b[6] == 0 and (b[4] or "").strip()],
                    key=lambda b: (round(b[1], 1), round(b[0], 1)),
                )
                # Group wrapped lines belonging to the same paragraph while keeping headings/paragraphs separate
                paras: list[str] = []
                prev_y1: float | None = None
                prev_h: float = 14.0
                for blk in text_blocks:
                    y0, y1 = float(blk[1]), float(blk[3])
                    blk_paras = _clean_page_text(str(blk[4]))
                    if not blk_paras:
                        continue
                    for bp in blk_paras:
                        gap = (y0 - prev_y1) if prev_y1 is not None else 999.0
                        same_para = (
                            paras
                            and gap < max(10.0, prev_h * 0.72)
                            and not re.search(r"[.!?।॥:]$", paras[-1])
                            and len(paras[-1].split()) >= 6
                        )
                        if same_para:
                            if paras[-1].endswith("-"):
                                paras[-1] = paras[-1][:-1] + bp
                            else:
                                paras[-1] = f"{paras[-1]} {bp}"
                        else:
                            paras.append(bp)
                    prev_y1 = y1
                    prev_h = max(10.0, y1 - y0)
                if not paras:
                    raw = page.get_text("text") or ""
                    paras = _clean_page_text(raw)
                pages.append(
                    {
                        "page": idx + 1,
                        "paragraphs": paras,
                        "text": "\n\n".join(paras),
                        "word_count": sum(len(p.split()) for p in paras),
                    }
                )
        finally:
            doc.close()
    except Exception:
        pages = []

    # Fallback if PyMuPDF failed or extracted nothing
    total_words = sum(p["word_count"] for p in pages)
    if total_words == 0:
        try:
            reader = PdfReader(io.BytesIO(pdf_bytes))
            pages = []
            for idx, page in enumerate(reader.pages):
                raw = page.extract_text() or ""
                paras = _clean_page_text(raw)
                pages.append(
                    {
                        "page": idx + 1,
                        "paragraphs": paras,
                        "text": "\n\n".join(paras),
                        "word_count": sum(len(p.split()) for p in paras),
                    }
                )
        except Exception as exc:
            raise ValueError(f"Could not read this PDF file: {exc}") from exc

    return pages


def build_text_pages(raw_text: str) -> list[dict[str, Any]]:
    """Structure pasted plain text into the same page/paragraph format."""
    paras = _clean_page_text(raw_text)
    if not paras:
        return []
    return [
        {
            "page": 1,
            "paragraphs": paras,
            "text": "\n\n".join(paras),
            "word_count": sum(len(p.split()) for p in paras),
        }
    ]


def ensure_sample_pdf(path: Path) -> Path:
    """Create a friendly 2-page English sample PDF for instant testing."""
    if path.exists() and path.stat().st_size > 1000:
        return path

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()

    page1_lines = [
        ("Mornings in the Misty Hills", 20, True),
        ("A Short Story About Learning, Nature, and Language", 11, False),
        (
            "High in the green slopes of the Western Ghats, morning arrives quietly. "
            "Sunlight filters through tall silver oak trees and warms the damp earth "
            "around rows of blossoming coffee plants.",
            12,
            False,
        ),
        (
            "Every sunrise, a young student named Ananya walks down the stone path "
            "carrying her favorite notebook and a warm brass cup of filter coffee. "
            "She loves listening to stories shared by her grandmother in their village.",
            12,
            False,
        ),
        (
            "Her grandmother always says that every language is a window into a "
            "different heart. When we translate a good book into our mother tongue, "
            "knowledge travels farther and becomes welcoming to everyone.",
            12,
            False,
        ),
    ]

    page2_lines = [
        ("Chapter 2: The Power of Listening", 18, True),
        (
            "During the monsoon rains, reading printed pages can feel tiring for "
            "busy commuters and tired eyes. Listening to a clear voice read aloud "
            "lets stories accompany us on morning walks, bus rides, and quiet evenings.",
            12,
            False,
        ),
        (
            "When each spoken word lights up gently on the screen, students can "
            "follow along effortlessly. They improve pronunciation, build vocabulary, "
            "and enjoy literature across Hindi, Kannada, Tamil, Telugu, Bengali, and beyond.",
            12,
            False,
        ),
        (
            "Try clicking any highlighted word below to jump straight to that moment "
            "in the audio, or download the MP3 file to listen offline anytime you wish.",
            12,
            False,
        ),
    ]

    for page_items in (page1_lines, page2_lines):
        page = doc.new_page(width=595, height=842)
        y = 72
        for text, size, is_heading in page_items:
            rect = pymupdf.Rect(64, y, 531, y + (54 if is_heading else 110))
            fontname = "hebo" if is_heading else "helv"
            color = (0.12, 0.11, 0.10) if is_heading else (0.22, 0.20, 0.18)
            rc = page.insert_textbox(
                rect,
                text,
                fontsize=size,
                fontname=fontname,
                color=color,
                lineheight=1.45,
            )
            # Advance y comfortably based on rough line wrapping
            chars_per_line = max(25, int(467 / (size * 0.52)))
            est_lines = max(1, (len(text) // chars_per_line) + 1)
            y += est_lines * size * 1.55 + (16 if is_heading else 18)
            _ = rc

    doc.save(str(path))
    doc.close()
    return path
