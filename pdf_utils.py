"""PDF text extraction (with font/heading metadata) and built-in sample PDF creators."""

from __future__ import annotations

import io
import re
import statistics
from pathlib import Path
from typing import Any

import pymupdf
from pypdf import PdfReader


def _clean_page_text(raw: str) -> list[str]:
    """Convert raw PDF page text into clean paragraphs."""
    if not raw:
        return []
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    blocks = re.split(r"\n\s*\n+", text)
    paragraphs: list[str] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        joined = " ".join(lines)
        joined = re.sub(r"[ \t]+", " ", joined).strip()
        if joined:
            paragraphs.append(joined)
    return paragraphs


def extract_pdf_pages(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """Extract structured page paragraphs and lightweight layout cues from PDF bytes.

    Tries PyMuPDF dict extraction first (best Unicode, Indic scripts, and font/bold info),
    falling back to pypdf.
    """
    pages: list[dict[str, Any]] = []
    all_font_sizes: list[float] = []

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            raw_page_items: list[list[dict[str, Any]]] = []
            for idx, page in enumerate(doc):
                pdict = page.get_text("dict") or {}
                items: list[dict[str, Any]] = []
                for blk in pdict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    lines_data = blk.get("lines") or []
                    prev_y1: float | None = None
                    prev_h: float = 12.0
                    cur_text_parts: list[str] = []
                    cur_sizes: list[float] = []
                    cur_bold_chars = 0
                    cur_total_chars = 0
                    cur_y0 = 0.0

                    def _flush() -> None:
                        nonlocal cur_text_parts, cur_sizes, cur_bold_chars, cur_total_chars
                        joined = re.sub(r"[ \t]+", " ", " ".join(cur_text_parts)).strip()
                        if joined:
                            avg_size = sum(cur_sizes) / len(cur_sizes) if cur_sizes else 11.0
                            is_bold = cur_total_chars > 0 and (cur_bold_chars / cur_total_chars) >= 0.6
                            items.append(
                                {
                                    "text": joined,
                                    "font_size": round(avg_size, 1),
                                    "is_bold": is_bold,
                                    "y0": round(cur_y0, 1),
                                }
                            )
                            all_font_sizes.append(round(avg_size, 1))
                        cur_text_parts = []
                        cur_sizes = []
                        cur_bold_chars = 0
                        cur_total_chars = 0

                    for ln in lines_data:
                        bbox = ln.get("bbox") or [0, 0, 0, 0]
                        y0, y1 = float(bbox[1]), float(bbox[3])
                        spans = ln.get("spans") or []
                        line_txt = "".join(str(sp.get("text") or "") for sp in spans).strip()
                        if not line_txt:
                            continue
                        line_sizes = [float(sp.get("size") or 11.0) for sp in spans if (sp.get("text") or "").strip()]
                        line_avg_size = sum(line_sizes) / len(line_sizes) if line_sizes else 11.0
                        line_bold = 0
                        line_total = 0
                        for sp in spans:
                            t = (sp.get("text") or "").strip()
                            if not t:
                                continue
                            fname = str(sp.get("font") or "").lower()
                            flags = int(sp.get("flags") or 0)
                            if (flags & 16) or ("bold" in fname) or ("black" in fname) or ("heavy" in fname):
                                line_bold += len(t)
                            line_total += len(t)

                        gap = (y0 - prev_y1) if prev_y1 is not None else 999.0
                        prev_joined = cur_text_parts[-1] if cur_text_parts else ""
                        should_split = (
                            not cur_text_parts
                            or gap > max(9.5, prev_h * 0.72)
                            or bool(re.search(r"[.!?।॥:]$", prev_joined))
                            or (cur_sizes and abs(line_avg_size - (sum(cur_sizes) / len(cur_sizes))) >= 1.4)
                        )
                        if should_split and cur_text_parts:
                            _flush()
                        if not cur_text_parts:
                            cur_y0 = y0
                        if cur_text_parts and cur_text_parts[-1].endswith("-"):
                            cur_text_parts[-1] = cur_text_parts[-1][:-1] + line_txt
                        else:
                            cur_text_parts.append(line_txt)
                        cur_sizes.append(line_avg_size)
                        cur_bold_chars += line_bold
                        cur_total_chars += line_total
                        prev_y1 = y1
                        prev_h = max(10.0, y1 - y0)

                    _flush()

                items.sort(key=lambda it: it["y0"])
                raw_page_items.append(items)

            body_size = statistics.median(all_font_sizes) if all_font_sizes else 11.0
            for idx, items in enumerate(raw_page_items):
                para_meta: list[dict[str, Any]] = []
                paras: list[str] = []
                for it in items:
                    txt = it["text"].replace("\x00", "").strip()
                    if not txt:
                        continue
                    wc = len(txt.split())
                    is_heading = (
                        wc <= 18
                        and (it["font_size"] >= body_size + 1.3 or (it["is_bold"] and wc <= 14))
                    )
                    paras.append(txt)
                    para_meta.append(
                        {
                            "text": txt,
                            "font_size": it["font_size"],
                            "is_bold": it["is_bold"],
                            "is_heading": is_heading,
                        }
                    )
                pages.append(
                    {
                        "page": idx + 1,
                        "paragraphs": paras,
                        "para_meta": para_meta,
                        "text": "\n\n".join(paras),
                        "word_count": sum(len(p.split()) for p in paras),
                    }
                )
        finally:
            doc.close()
    except Exception:
        pages = []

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
                        "para_meta": [
                            {"text": p, "font_size": 11.0, "is_bold": False, "is_heading": False}
                            for p in paras
                        ],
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
            "para_meta": [
                {"text": p, "font_size": 11.0, "is_bold": False, "is_heading": False}
                for p in paras
            ],
            "text": "\n\n".join(paras),
            "word_count": sum(len(p.split()) for p in paras),
        }
    ]


def ensure_sample_pdf(path: Path) -> Path:
    """Create a friendly 2-page English sample story PDF for instant testing."""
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
            rect = pymupdf.Rect(64, y, 531, y + (54 if is_heading else 120))
            fontname = "hebo" if is_heading else "helv"
            color = (0.12, 0.11, 0.10) if is_heading else (0.22, 0.20, 0.18)
            page.insert_textbox(rect, text, fontsize=size, fontname=fontname, color=color, lineheight=1.42)
            chars_per_line = max(25, int(467 / (size * 0.52)))
            est_lines = max(1, (len(text) // chars_per_line) + 1)
            y += est_lines * size * 1.55 + (16 if is_heading else 20)

    doc.save(str(path))
    doc.close()
    return path


def ensure_sample_qa_pdf(path: Path) -> Path:
    """Create a realistic sample Question Paper PDF with Index, Instructions, and Q&A pairs."""
    if path.exists() and path.stat().st_size > 1000:
        return path

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()

    # Page 1: Table of Contents / Index + Exam Instructions (should be auto-ignored!)
    p1 = doc.new_page(width=595, height=842)
    p1_items = [
        ("Science Exam Question Bank", 22, True),
        ("Table of Contents", 15, True),
        ("1. General Exam Instructions .................... Page 1", 11, False),
        ("2. Q1: Photosynthesis ........................... Page 2", 11, False),
        ("3. Q2: Newton's Second Law ...................... Page 2", 11, False),
        ("4. Q3: The Water Cycle .......................... Page 2", 11, False),
        ("General Instructions:", 14, True),
        ("Time Allowed: 2 Hours. Maximum Marks: 50. All questions are compulsory.", 11, False),
        ("Write your Roll Number clearly on the top right corner of the answer sheet.", 11, False),
        ("Copyright 2026 Academic Study Press. All rights reserved.", 10, False),
    ]
    y = 72
    for text, size, is_heading in p1_items:
        p1.insert_textbox(
            pymupdf.Rect(64, y, 531, y + 60),
            text,
            fontsize=size,
            fontname="hebo" if is_heading else "helv",
            color=(0.12, 0.11, 0.10) if is_heading else (0.25, 0.23, 0.20),
            lineheight=1.4,
        )
        y += size * 2.2 + (8 if is_heading else 6)

    # Page 2: Actual Question & Answers (should become 3 separate audio tracks!)
    p2 = doc.new_page(width=595, height=842)
    p2_items = [
        ("Q1. What is photosynthesis and why is it important?", 13, True),
        (
            "Answer: Photosynthesis is the natural process by which green plants use sunlight, "
            "water, and carbon dioxide to produce food and release oxygen. It is essential "
            "because it supplies oxygen for living beings and forms the base of the food chain.",
            12,
            False,
        ),
        ("Q2. State Newton's second law of motion with an example.", 13, True),
        (
            "Answer: Newton's second law states that the acceleration of an object depends on "
            "the net force acting on it and its mass, written as force equals mass times "
            "acceleration. For example, pushing an empty shopping cart accelerates faster "
            "than pushing a heavily loaded cart with the same force.",
            12,
            False,
        ),
        ("Q3. Explain the three main stages of the water cycle.", 13, True),
        (
            "Answer: The water cycle has three main stages: evaporation, where sunlight turns "
            "water into vapor; condensation, where cooling vapor forms clouds; and precipitation, "
            "where water falls back to Earth as rain or snow.",
            12,
            False,
        ),
    ]
    y = 72
    for text, size, is_heading in p2_items:
        p2.insert_textbox(
            pymupdf.Rect(64, y, 531, y + (56 if is_heading else 120)),
            text,
            fontsize=size,
            fontname="hebo" if is_heading else "helv",
            color=(0.12, 0.11, 0.10) if is_heading else (0.22, 0.20, 0.18),
            lineheight=1.45,
        )
        chars_per_line = max(25, int(467 / (size * 0.52)))
        est_lines = max(1, (len(text) // chars_per_line) + 1)
        y += est_lines * size * 1.55 + (10 if is_heading else 22)

    doc.save(str(path))
    doc.close()
    return path
