"""Smart PDF analyzer: filters out index/TOC/boilerplate and splits into Topics or Q&A tracks.

Uses optional Gemini AI (when GEMINI_API_KEY env var is set) for deep semantic grouping,
and automatically falls back to a fast, reliable built-in structural + heuristic analyzer
so the app works out-of-the-box with zero API keys required.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from typing import Any

import requests

# ---------- Noise / Unrelated Content Patterns ----------

_TOC_HEADER_RE = re.compile(
    r"^(table\s+of\s+contents|contents|index|list\s+of\s+(figures|tables|abbreviations)|syllabus|curriculum|outline|schedule)\b",
    re.IGNORECASE,
)
_FRONT_BACK_HEADER_RE = re.compile(
    r"^(acknowledgements?|acknowledgments?|preface|foreword|dedication|copyright|bibliography|references|glossary|appendix|about\s+the\s+author|disclaimer|errata|colophon|certificate|declaration)\b",
    re.IGNORECASE,
)
_INSTRUCTIONS_HEADER_RE = re.compile(
    r"^(general\s+instructions?|instructions?\s+to\s+(candidates|students)|exam\s+instructions?|important\s+notes?|directions?|note\s*:)\b",
    re.IGNORECASE,
)
_BOILERPLATE_LINE_RE = re.compile(
    r"(all\s+rights\s+reserved|copyright\s*[©\d]|isbn[\s:-]*[\d\-xX]+|time\s*allowed\s*:|max(imum)?\s*marks\s*:|"
    r"roll\s*number|all\s+questions\s+are\s+compulsory|attempt\s+all\s+questions|write\s+your\s+roll|"
    r"total\s+(no\.?\s*of\s*)?(pages|questions)\s*:|use\s+black\s+or\s+blue|printed\s+at|published\s+by|"
    r"www\.\S+|https?://\S+|^page\s+\d+(\s+of\s+\d+)?$|^[\-–—]?\s*\d+\s*[\-–—]?$)",
    re.IGNORECASE,
)
_DOT_LEADER_RE = re.compile(r"(\.{3,}|…{2,}|_{4,})\s*(page\s*)?\d+\s*$", re.IGNORECASE)
_TOC_TRAILING_PAGE_RE = re.compile(r"^(?:\d+(?:\.\d+)*[.)]?\s+)?[A-Za-z][^.!?\n]{3,75}\s+(?:page\s+)?\d{1,4}$", re.IGNORECASE)

# ---------- Question / Answer / Topic Split Patterns ----------

_QUESTION_START_RE = re.compile(
    r"^(?:Q(?:uestion|n)?\.?\s*\d+[\).:\-\s]+|\d+[\).]\s+(?=.*\?)|(?:Que|Q)\s*\d+[\).:\-\s]+)",
    re.IGNORECASE,
)
_ANSWER_START_RE = re.compile(
    r"^(?:Ans(?:wer)?\.?\s*[\d]*[:\.\-\)\s]+|Sol(?:ution)?\.?\s*[\d]*[:\.\-\)\s]+)",
    re.IGNORECASE,
)
_CHAPTER_TOPIC_RE = re.compile(
    r"^(?:chapter|unit|module|lesson|topic|section|part|lecture|article|exercise|experiment)\s+[0-9ivxlcdm]+[\s.:\-]*",
    re.IGNORECASE,
)
_NUMBERED_HEADING_RE = re.compile(r"^\d+(?:\.\d+){0,2}[\).]\s+[A-Z][\w\s,:'\"&()\-/]{2,70}$")


def _norm_header_key(text: str) -> str:
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", text.strip().lower()))


def _short_title(text: str, max_len: int = 72) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[: max_len - 1].rsplit(" ", 1)[0]
    return (cut or clean[: max_len - 1]) + "…"


def _detect_repeated_headers_footers(pages: list[dict[str, Any]]) -> set[str]:
    """Identify lines repeated on >= 3 pages (running headers/footers)."""
    if len(pages) < 3:
        return set()
    page_counter: Counter[str] = Counter()
    for p in pages:
        seen_on_page: set[str] = set()
        paras = p.get("paragraphs") or []
        edge_paras = paras[:2] + paras[-2:]
        for txt in edge_paras:
            if len(txt) <= 90:
                k = _norm_header_key(txt)
                if k and k not in seen_on_page:
                    seen_on_page.add(k)
                    page_counter[k] += 1
    threshold = max(3, int(len(pages) * 0.6))
    return {k for k, cnt in page_counter.items() if cnt >= threshold}


def _classify_page_boilerplate(paras: list[str]) -> str | None:
    """Return a human-readable ignore reason if an entire page is Index/TOC/Cover boilerplate."""
    if not paras:
        return None
    joined = " ".join(paras[:6])
    toc_lines = sum(1 for t in paras if _DOT_LEADER_RE.search(t) or _TOC_TRAILING_PAGE_RE.match(t.strip()))
    if len(paras) >= 3 and (toc_lines / len(paras)) >= 0.45:
        return "Table of Contents / Index"
    if any(_TOC_HEADER_RE.match(t.strip()) for t in paras[:3]) and toc_lines >= 2:
        return "Table of Contents / Index"
    first_short = paras[0].strip()
    if _FRONT_BACK_HEADER_RE.match(first_short) and len(paras) <= 12:
        if any(w in first_short.lower() for w in ("reference", "bibliograph")):
            return "References / Bibliography"
        if "glossar" in first_short.lower():
            return "Glossary"
        if "acknowledg" in first_short.lower():
            return "Acknowledgements"
        return "Front / Back Matter"
    # Very sparse cover page
    total_words = sum(len(t.split()) for t in paras)
    if total_words <= 22 and not any(t.endswith("?") for t in paras) and not _QUESTION_START_RE.match(joined):
        return "Cover / Title Page"
    return None


def _is_noise_paragraph(text: str, repeated_headers: set[str], in_skip_zone: str | None) -> tuple[bool, str | None, str | None]:
    """Check whether a paragraph is unrelated noise.

    Returns (is_noise, reason, updated_skip_zone).
    """
    t = text.strip()
    if not t:
        return True, "Empty text", in_skip_zone

    if _norm_header_key(t) in repeated_headers:
        return True, "Repeated header / footer", in_skip_zone

    if _DOT_LEADER_RE.search(t) or _TOC_TRAILING_PAGE_RE.match(t):
        return True, "Index / Contents line", "Table of Contents / Index"

    if _TOC_HEADER_RE.match(t) and len(t.split()) <= 6:
        return True, "Table of Contents / Index", "Table of Contents / Index"

    if _INSTRUCTIONS_HEADER_RE.match(t) and len(t.split()) <= 8:
        return True, "Exam Instructions", "Exam Instructions"

    if _FRONT_BACK_HEADER_RE.match(t) and len(t.split()) <= 6:
        return True, _short_title(t, 40), _short_title(t, 40)

    # Exit skip zone when an actual Question or Chapter/Topic heading arrives!
    if in_skip_zone and (_QUESTION_START_RE.match(t) or _CHAPTER_TOPIC_RE.match(t)):
        in_skip_zone = None

    if in_skip_zone:
        if _BOILERPLATE_LINE_RE.search(t) or len(t.split()) <= 26 or in_skip_zone == "Table of Contents / Index":
            return True, in_skip_zone, in_skip_zone
        # Longer real body paragraph exits instructions zone automatically
        in_skip_zone = None

    if _BOILERPLATE_LINE_RE.search(t) and len(t.split()) <= 24:
        return True, "Boilerplate / Metadata", None

    # Standalone short numeric/symbol line (like page numbers)
    if re.match(r"^[\d\s\-–—/.:|()]+$", t):
        return True, "Page number / Symbol", None

    return False, None, None


def _build_section(idx: int, title: str, kind: str, paras: list[dict[str, Any]], include: bool = True, reason: str = "") -> dict[str, Any]:
    texts = [p["text"] for p in paras if p["text"].strip()]
    pages = sorted({int(p["page"]) for p in paras})
    word_count = sum(len(t.split()) for t in texts)
    est_sec = max(2, int(round(word_count / 2.25)))  # ~135 WPM comfortable speech rate
    combined = "\n\n".join(texts)
    preview = combined[:180] + ("…" if len(combined) > 180 else "")
    return {
        "id": f"sec_{idx}",
        "index": idx,
        "title": _short_title(title, 78),
        "kind": kind,  # "qa" | "topic" | "ignored"
        "include": include,
        "reason": reason,
        "pages": pages,
        "page_label": f"Page {pages[0]}" if len(pages) == 1 else (f"Pages {pages[0]}–{pages[-1]}" if pages else ""),
        "word_count": word_count,
        "est_seconds": est_sec,
        "preview": preview,
        "paragraphs": [{"page": int(p["page"]), "text": p["text"]} for p in paras],
    }


def _analyze_builtin(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Fast, accurate structural PDF analyzer (no external API key required)."""
    repeated = _detect_repeated_headers_footers(pages)

    kept_paras: list[dict[str, Any]] = []
    ignored_groups: dict[str, list[dict[str, Any]]] = {}

    for page in pages:
        pnum = int(page.get("page", 1))
        meta_list = page.get("para_meta") or [
            {"text": t, "is_heading": False, "is_bold": False, "font_size": 11.0}
            for t in (page.get("paragraphs") or [])
        ]
        plain_texts = [m["text"] for m in meta_list if (m.get("text") or "").strip()]

        # Whole-page boilerplate check (only skip whole page if doc has >1 page)
        if len(pages) > 1:
            page_reason = _classify_page_boilerplate(plain_texts)
            if page_reason:
                ignored_groups.setdefault(page_reason, []).extend(
                    {"page": pnum, "text": t} for t in plain_texts
                )
                continue

        skip_zone: str | None = None
        for m in meta_list:
            txt = (m.get("text") or "").strip()
            if not txt:
                continue
            is_noise, reason, skip_zone = _is_noise_paragraph(txt, repeated, skip_zone)
            if is_noise:
                ignored_groups.setdefault(reason or "Unrelated content", []).append(
                    {"page": pnum, "text": txt}
                )
            else:
                kept_paras.append(
                    {
                        "page": pnum,
                        "text": txt,
                        "is_heading": bool(m.get("is_heading")),
                        "is_bold": bool(m.get("is_bold")),
                        "font_size": float(m.get("font_size") or 11.0),
                    }
                )

    # Fallback: if heuristics were overly aggressive and kept nothing, keep everything cleanly
    if not kept_paras:
        ignored_groups = {}
        for page in pages:
            pnum = int(page.get("page", 1))
            for txt in (page.get("paragraphs") or []):
                if txt.strip():
                    kept_paras.append({"page": pnum, "text": txt.strip(), "is_heading": False, "is_bold": False, "font_size": 11.0})

    # Detect whether this document is a Question Paper / Q&A sheet
    q_indices = [
        i for i, p in enumerate(kept_paras)
        if _QUESTION_START_RE.match(p["text"])
        or (p["text"].endswith("?") and len(p["text"].split()) <= 30 and (p["is_heading"] or p["is_bold"] or i == 0))
    ]
    ans_count = sum(1 for p in kept_paras if _ANSWER_START_RE.match(p["text"]))

    sections: list[dict[str, Any]] = []
    doc_type = "topics"

    if len(q_indices) >= 2 or (len(q_indices) >= 1 and ans_count >= 1):
        doc_type = "qa"
        # Optional short intro before Q1
        if q_indices[0] > 0:
            lead = kept_paras[: q_indices[0]]
            if sum(len(x["text"].split()) for x in lead) >= 10:
                sections.append(_build_section(len(sections) + 1, "Introduction", "topic", lead, True))
        for pos, start_i in enumerate(q_indices):
            end_i = q_indices[pos + 1] if pos + 1 < len(q_indices) else len(kept_paras)
            chunk = kept_paras[start_i:end_i]
            title = _short_title(chunk[0]["text"], 78)
            sections.append(_build_section(len(sections) + 1, title, "qa", chunk, True))
    else:
        # Split by Chapters / Topics / Visual Headings
        heading_indices: list[int] = []
        for i, p in enumerate(kept_paras):
            t = p["text"]
            wc = len(t.split())
            if _CHAPTER_TOPIC_RE.match(t) and wc <= 18:
                heading_indices.append(i)
            elif _NUMBERED_HEADING_RE.match(t) and wc <= 14:
                heading_indices.append(i)
            elif p["is_heading"] and wc <= 16 and not re.search(r"[.!?।॥]$", t):
                heading_indices.append(i)

        if len(heading_indices) >= 2:
            if heading_indices[0] > 0:
                lead = kept_paras[: heading_indices[0]]
                if sum(len(x["text"].split()) for x in lead) >= 10:
                    sections.append(_build_section(len(sections) + 1, "Overview", "topic", lead, True))
            for pos, start_i in enumerate(heading_indices):
                end_i = heading_indices[pos + 1] if pos + 1 < len(heading_indices) else len(kept_paras)
                chunk = kept_paras[start_i:end_i]
                title = chunk[0]["text"]
                sections.append(_build_section(len(sections) + 1, title, "topic", chunk, True))
        elif len(heading_indices) == 1 and heading_indices[0] == 0:
            sections.append(_build_section(1, kept_paras[0]["text"], "topic", kept_paras, True))
        else:
            # Group cleanly by page when no explicit headings exist (if multi-page) or 1 single topic
            by_page: dict[int, list[dict[str, Any]]] = {}
            for p in kept_paras:
                by_page.setdefault(p["page"], []).append(p)
            if len(by_page) >= 2:
                for pnum in sorted(by_page):
                    chunk = by_page[pnum]
                    first_words = _short_title(chunk[0]["text"], 52)
                    sections.append(_build_section(len(sections) + 1, f"Page {pnum}: {first_words}", "topic", chunk, True))
            else:
                sections.append(_build_section(1, _short_title(kept_paras[0]["text"], 64), "topic", kept_paras, True))

    # Build inspectable ignored sections (so users can toggle anything back ON if they want)
    ignored_sections: list[dict[str, Any]] = []
    for reason, plist in ignored_groups.items():
        if not plist:
            continue
        ignored_sections.append(
            _build_section(len(sections) + len(ignored_sections) + 1, reason, "ignored", plist, include=False, reason=reason)
        )

    total_kept_words = sum(s["word_count"] for s in sections)
    total_ignored_words = sum(s["word_count"] for s in ignored_sections)
    kind_label = "Question Paper (Q&A)" if doc_type == "qa" else "Topics / Chapters"

    return {
        "engine": "smart_local",
        "engine_label": "Smart Auto-Analysis",
        "doc_type": doc_type,
        "doc_type_label": kind_label,
        "summary": (
            f"Found {len(sections)} {('question & answer item' if doc_type == 'qa' else 'topic')}{'s' if len(sections) != 1 else ''}"
            + (f" and ignored {len(ignored_sections)} unrelated section{'s' if len(ignored_sections) != 1 else ''} (index, instructions, etc.)" if ignored_sections else "")
            + "."
        ),
        "kept_words": total_kept_words,
        "ignored_words": total_ignored_words,
        "sections": sections,
        "ignored_sections": ignored_sections,
    }


def _analyze_with_gemini(pages: list[dict[str, Any]], api_key: str) -> dict[str, Any] | None:
    """Optional Gemini AI semantic analyzer when GEMINI_API_KEY env var is configured."""
    blocks: list[dict[str, Any]] = []
    for page in pages:
        pnum = int(page.get("page", 1))
        for txt in page.get("paragraphs") or []:
            t = txt.strip()
            if t:
                blocks.append({"id": len(blocks), "page": pnum, "text": t})

    if not blocks or len(blocks) > 220:
        return None  # Fall back to fast local analyzer for gigantic PDFs

    compact_input = "\n".join(f"[{b['id']}|p{b['page']}] {b['text'][:240]}" for b in blocks)
    prompt = (
        "Analyze this extracted PDF text list. Ignore table of contents, index, cover page, copyright, "
        "exam instructions, roll number/marks boilerplate, running headers/footers, and bibliography. "
        "Group the remaining relevant content into clean standalone audio tracks: "
        "- If it is a Question Paper / Q&A document, create ONE item per Question together with its Answer (doc_type='qa'). "
        "- Otherwise create ONE item per Topic / Chapter / Section (doc_type='topics'). "
        "Return strict JSON with keys: "
        '{"doc_type":"qa"|"topics","sections":[{"title":"short title","kind":"qa"|"topic","block_ids":[0,1]}],'
        '"ignored":[{"reason":"Index / Instructions / etc.","block_ids":[2,3]}]}. '
        "Every block ID should appear once. Do not rewrite text, only reference block_ids.\n\n"
        + compact_input
    )

    resp = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}",
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        },
        timeout=25,
    )
    if resp.status_code != 200:
        return None
    raw_text = (
        resp.json()
        .get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
    )
    data = json.loads(raw_text)
    block_map = {b["id"]: b for b in blocks}

    sections: list[dict[str, Any]] = []
    for item in data.get("sections") or []:
        b_list = [block_map[bid] for bid in (item.get("block_ids") or []) if bid in block_map]
        if not b_list:
            continue
        sections.append(
            _build_section(
                len(sections) + 1,
                str(item.get("title") or f"Section {len(sections) + 1}"),
                "qa" if item.get("kind") == "qa" else "topic",
                b_list,
                include=True,
            )
        )

    if not sections:
        return None

    ignored_sections: list[dict[str, Any]] = []
    for item in data.get("ignored") or []:
        b_list = [block_map[bid] for bid in (item.get("block_ids") or []) if bid in block_map]
        if not b_list:
            continue
        reason = str(item.get("reason") or "Unrelated content")
        ignored_sections.append(
            _build_section(len(sections) + len(ignored_sections) + 1, reason, "ignored", b_list, include=False, reason=reason)
        )

    doc_type = "qa" if data.get("doc_type") == "qa" else "topics"
    return {
        "engine": "gemini_ai",
        "engine_label": "Gemini AI Analysis",
        "doc_type": doc_type,
        "doc_type_label": "Question Paper (Q&A)" if doc_type == "qa" else "Topics / Chapters",
        "summary": (
            f"AI found {len(sections)} {('question & answer item' if doc_type == 'qa' else 'topic')}{'s' if len(sections) != 1 else ''}"
            + (f" and skipped {len(ignored_sections)} unrelated section{'s' if len(ignored_sections) != 1 else ''}." if ignored_sections else ".")
        ),
        "kept_words": sum(s["word_count"] for s in sections),
        "ignored_words": sum(s["word_count"] for s in ignored_sections),
        "sections": sections,
        "ignored_sections": ignored_sections,
    }


def analyze_document(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze extracted PDF pages, upgrading to Gemini AI when GEMINI_API_KEY is configured."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            ai_res = _analyze_with_gemini(pages, api_key)
            if ai_res:
                return ai_res
        except Exception:
            pass
    return _analyze_builtin(pages)
