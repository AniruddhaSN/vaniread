"""Multi-provider translation, romanization, and language detection helpers."""

from __future__ import annotations

import re
import time
from typing import Any

import requests

from languages import detect_script_language

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Mozilla/5.0 (compatible; VaniRead/1.0)"})


def _chunk_text(text: str, max_len: int = 1200) -> list[str]:
    """Split long paragraphs on sentence boundaries while respecting max_len."""
    if len(text) <= max_len:
        return [text]
    sentences = re.split(r"(?<=[.!?।॥])\s+", text)
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        if not sent:
            continue
        if len(sent) > max_len:
            if cur:
                chunks.append(cur.strip())
                cur = ""
            # Hard-split oversized sentence by words
            words = sent.split()
            buf = ""
            for w in words:
                if len(buf) + len(w) + 1 > max_len:
                    if buf:
                        chunks.append(buf.strip())
                    buf = w
                else:
                    buf = f"{buf} {w}".strip()
            if buf:
                chunks.append(buf.strip())
        elif len(cur) + len(sent) + 1 <= max_len:
            cur = f"{cur} {sent}".strip()
        else:
            chunks.append(cur.strip())
            cur = sent
    if cur:
        chunks.append(cur.strip())
    return chunks


def _gtx_translate(text: str, source: str, target: str) -> str:
    """Translate using Google Translate public GTX endpoint."""
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            resp = _SESSION.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source or "auto",
                    "tl": target,
                    "dt": "t",
                    "q": text,
                },
                timeout=12,
            )
            if resp.status_code == 200:
                data = resp.json()
                parts = data[0] if isinstance(data, list) and data else []
                translated = "".join(seg[0] for seg in parts if isinstance(seg, list) and seg[0])
                if translated.strip():
                    return translated.strip()
            last_err = RuntimeError(f"GTX returned HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"Google Translate request failed: {last_err}")


def _mymemory_translate(text: str, source: str, target: str) -> str:
    """Fallback translator via MyMemory public REST API."""
    sl = source if source and source != "auto" else "en"
    # MyMemory expects base code like 'en|kn'
    sl = sl.split("-")[0]
    tl = target.split("-")[0]
    if len(text) > 480:
        parts = _chunk_text(text, max_len=450)
        return " ".join(_mymemory_translate(p, sl, tl) for p in parts)

    resp = _SESSION.get(
        "https://api.mymemory.translated.net/get",
        params={"q": text, "langpair": f"{sl}|{tl}"},
        timeout=12,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"MyMemory returned HTTP {resp.status_code}")
    data = resp.json()
    tx = (data.get("responseData") or {}).get("translatedText")
    if not tx or not str(tx).strip():
        raise RuntimeError("MyMemory returned an empty translation")
    return str(tx).strip()


def translate_text(
    text: str,
    source_code: str,
    target_code: str,
    preferred_provider: str | None = None,
) -> str:
    """Translate a paragraph with automatic chunking and fallback."""
    clean = text.strip()
    if not clean:
        return ""
    sl = (source_code or "auto").strip()
    tl = target_code.strip()

    chunks = _chunk_text(clean, max_len=1200)
    out: list[str] = []
    for chunk in chunks:
        if preferred_provider == "mymemory":
            out.append(_mymemory_translate(chunk, sl, tl))
        else:
            try:
                out.append(_gtx_translate(chunk, sl, tl))
            except Exception:
                out.append(_mymemory_translate(chunk, sl, tl))
    return " ".join(out)


def romanize_text(text: str, lang_code: str) -> str:
    """Return Latin transliteration of Indic script text for phonetic TTS."""
    clean = text.strip()
    if not clean:
        return ""
    chunks = _chunk_text(clean, max_len=800)
    results: list[str] = []
    for chunk in chunks:
        try:
            resp = _SESSION.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": lang_code,
                    "tl": "en",
                    "dt": "rm",
                    "q": chunk,
                },
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                rm_parts: list[str] = []
                if isinstance(data, list) and data and isinstance(data[0], list):
                    for seg in data[0]:
                        if isinstance(seg, list) and len(seg) > 3 and seg[3]:
                            rm_parts.append(str(seg[3]).strip())
                        elif isinstance(seg, list) and seg[0]:
                            rm_parts.append(str(seg[0]).strip())
                if rm_parts:
                    results.append(" ".join(rm_parts))
                    continue
        except Exception:
            pass
        results.append(chunk)
    return " ".join(results)


def detect_language(text: str) -> dict[str, Any]:
    """Detect source language using fast script check + remote GTX confirmation for Latin."""
    sample = text.strip()[:600]
    if not sample:
        return {"code": "en", "name": "English", "method": "default"}

    script_code, script_name = detect_script_language(sample)
    if script_code != "en":
        return {"code": script_code, "name": script_name, "method": "script"}

    # Distinguish English from other Latin-script languages using GTX auto-detect
    try:
        resp = _SESSION.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": "en", "dt": "t", "q": sample[:250]},
            timeout=5,
        )
        if resp.status_code == 200:
            data = resp.json()
            detected = data[2] if isinstance(data, list) and len(data) > 2 else "en"
            latin_names = {
                "en": "English",
                "es": "Spanish",
                "fr": "French",
                "de": "German",
                "pt": "Portuguese",
                "it": "Italian",
                "nl": "Dutch",
                "id": "Indonesian",
                "tr": "Turkish",
                "vi": "Vietnamese",
                "pl": "Polish",
                "sv": "Swedish",
                "lus": "Mizo",
            }
            if isinstance(detected, str) and detected:
                return {
                    "code": detected,
                    "name": latin_names.get(detected, detected.upper()),
                    "method": "gtx",
                }
    except Exception:
        pass

    return {"code": "en", "name": "English", "method": "script"}
