"""Text-to-Speech synthesis engine with exact word-level timestamp alignment.

Supports:
- edge-tts neural voices with exact WordBoundary timestamps
- Google Translate TTS fallback for Punjabi (pa) with chunk-accurate proportional timing
- Phonetic romanization mapping for Odia / Manipuri / Santali
- Exact MP3 frame duration measurement via mutagen
- SRT subtitle generation
"""

from __future__ import annotations

import asyncio
import io
import re
import unicodedata
from typing import Any, Callable

import edge_tts
import requests
from mutagen.mp3 import MP3

from translator import romanize_text

_GTTS_SESSION = requests.Session()
_GTTS_SESSION.headers.update({"User-Agent": "Mozilla/5.0"})

_STRIP_CHARS_RE = re.compile(r"[\s\.,!?;:\"'`()\[\]{}<>/\\|।॥\-–—_…«»“”‘’\u200b\u200c\u200d\ufeff]+")


def _norm_key(token: str) -> str:
    """Normalize a token for robust word-boundary matching across scripts."""
    norm = unicodedata.normalize("NFC", token.lower())
    return _STRIP_CHARS_RE.sub("", norm)


def _strip_id3(mp3_bytes: bytes) -> bytes:
    """Strip leading ID3v2 tag if present so raw MP3 frames concatenate cleanly."""
    if len(mp3_bytes) > 10 and mp3_bytes[:3] == b"ID3":
        size = (
            ((mp3_bytes[6] & 0x7F) << 21)
            | ((mp3_bytes[7] & 0x7F) << 14)
            | ((mp3_bytes[8] & 0x7F) << 7)
            | (mp3_bytes[9] & 0x7F)
        )
        offset = 10 + size
        if offset < len(mp3_bytes):
            return mp3_bytes[offset:]
    return mp3_bytes


def get_mp3_duration(mp3_bytes: bytes) -> float:
    """Measure exact MP3 duration in seconds using mutagen."""
    if not mp3_bytes:
        return 0.0
    try:
        audio = MP3(io.BytesIO(mp3_bytes))
        return float(audio.info.length)
    except Exception:
        return 0.0


def _rate_to_edge_str(speed: float) -> str:
    """Convert numeric speed (0.75, 1.0, 1.25, 1.5) to edge-tts rate string."""
    pct = int(round((speed - 1.0) * 100))
    pct = max(-50, min(100, pct))
    return f"{pct:+d}%"


def _align_word_boundaries(
    display_words: list[str],
    boundaries: list[tuple[str, float, float]],
    chunk_offset: float,
    chunk_duration: float,
) -> list[dict[str, Any]]:
    """Align edge-tts WordBoundary events to display words monotonically."""
    n = len(display_words)
    if n == 0:
        return []

    if not boundaries:
        return _proportional_word_timings(display_words, chunk_offset, chunk_duration)

    assigned: list[tuple[float, float] | None] = [None] * n
    b_idx = 0
    num_b = len(boundaries)
    disp_keys = [_norm_key(w) for w in display_words]
    b_keys = [_norm_key(b[0]) for b in boundaries]

    for i in range(n):
        dk = disp_keys[i]
        if not dk:
            continue
        # Look ahead a small window in boundary stream for exact or prefix match
        found = -1
        for k in range(b_idx, min(num_b, b_idx + 6)):
            bk = b_keys[k]
            if not bk:
                continue
            if bk == dk or dk.startswith(bk) or bk.startswith(dk):
                found = k
                break
        if found != -1:
            start = boundaries[found][1]
            dur = max(0.05, boundaries[found][2])
            end = start + dur
            # Merge consecutive sub-tokens belonging to the same hyphenated/compound word
            next_k = found + 1
            if i + 1 < n and disp_keys[i + 1]:
                while next_k < num_b:
                    nbk = b_keys[next_k]
                    if not nbk:
                        next_k += 1
                        continue
                    if nbk == disp_keys[i + 1] or disp_keys[i + 1].startswith(nbk) or nbk.startswith(disp_keys[i + 1]):
                        break
                    if nbk in dk and len(nbk) >= 2:
                        end = max(end, boundaries[next_k][1] + max(0.05, boundaries[next_k][2]))
                        next_k += 1
                    else:
                        break
            assigned[i] = (start, end)
            b_idx = next_k

    # Fill any unmatched display words smoothly by interpolating between matched neighbors
    last_end = 0.0
    matched_indices = [i for i, v in enumerate(assigned) if v is not None]

    # If alignment matched very poorly (e.g. different script/romanization), fall back to proportional mapping
    if len(matched_indices) < max(1, int(n * 0.35)):
        first_start = boundaries[0][1]
        last_b_end = boundaries[-1][1] + max(0.05, boundaries[-1][2])
        span = max(0.1, min(chunk_duration, last_b_end) - first_start) if chunk_duration > 0 else max(0.1, last_b_end - first_start)
        return _proportional_word_timings(display_words, chunk_offset + first_start, span)

    result: list[dict[str, Any]] = []
    i = 0
    while i < n:
        if assigned[i] is not None:
            st, en = assigned[i]
            st = max(last_end, st)
            en = max(st + 0.04, en)
            result.append({"text": display_words[i], "start": round(chunk_offset + st, 3), "end": round(chunk_offset + en, 3)})
            last_end = en
            i += 1
        else:
            # Find next matched index
            j = i + 1
            while j < n and assigned[j] is None:
                j += 1
            gap_start = last_end
            gap_end = assigned[j][0] if j < n else max(gap_start + 0.25 * (j - i), chunk_duration)
            if gap_end <= gap_start:
                gap_end = gap_start + 0.12 * (j - i)
            slice_words = display_words[i:j]
            sub = _proportional_word_timings(slice_words, chunk_offset + gap_start, gap_end - gap_start)
            result.extend(sub)
            last_end = gap_end
            i = j

    return result


def _proportional_word_timings(words: list[str], offset: float, duration: float) -> list[dict[str, Any]]:
    """Assign smooth character-weighted timings to words inside a fixed span."""
    if not words:
        return []
    dur = max(0.12 * len(words), duration)
    weights = [max(2, len(_norm_key(w))) + (1.6 if re.search(r"[.!?,;:।॥]$", w) else 0.0) for w in words]
    total_w = sum(weights) or 1.0
    cur = offset
    out: list[dict[str, Any]] = []
    for w, wt in zip(words, weights):
        w_dur = dur * (wt / total_w)
        out.append({"text": w, "start": round(cur, 3), "end": round(cur + w_dur, 3)})
        cur += w_dur
    return out


async def _edge_synth_chunk(text: str, voice_id: str, speed: float) -> tuple[bytes, list[tuple[str, float, float]], float]:
    """Synthesize a single paragraph/chunk via edge-tts and measure exact MP3 duration."""
    rate_str = _rate_to_edge_str(speed)
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            comm = edge_tts.Communicate(text, voice_id, rate=rate_str, boundary="WordBoundary")
            audio = bytearray()
            boundaries: list[tuple[str, float, float]] = []
            async for chunk in comm.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    audio.extend(chunk["data"])
                elif ctype == "WordBoundary":
                    wtext = str(chunk.get("text") or "").strip()
                    off_sec = float(chunk.get("offset", 0)) / 10_000_000.0
                    dur_sec = float(chunk.get("duration", 0)) / 10_000_000.0
                    if wtext:
                        boundaries.append((wtext, off_sec, dur_sec))
            raw = bytes(audio)
            if not raw:
                raise RuntimeError("edge-tts returned empty audio")
            exact_dur = get_mp3_duration(raw)
            if exact_dur <= 0 and boundaries:
                exact_dur = boundaries[-1][1] + boundaries[-1][2] + 0.1
            return raw, boundaries, exact_dur
        except Exception as exc:
            last_err = exc
            await asyncio.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"Speech synthesis failed: {last_err}")


def _split_gtts_chunks(text: str, max_len: int = 165) -> list[str]:
    """Split text into short chunks accepted by Google Translate TTS."""
    sentences = re.split(r"(?<=[.!?।॥,])\s+", text.strip())
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) > max_len:
            if cur:
                chunks.append(cur)
                cur = ""
            buf = ""
            for w in sent.split():
                if len(buf) + len(w) + 1 > max_len:
                    if buf:
                        chunks.append(buf)
                    buf = w
                else:
                    buf = f"{buf} {w}".strip()
            if buf:
                chunks.append(buf)
        elif len(cur) + len(sent) + 1 <= max_len:
            cur = f"{cur} {sent}".strip()
        else:
            chunks.append(cur)
            cur = sent
    if cur:
        chunks.append(cur)
    return chunks


def _gtts_synth_paragraph(text: str, lang_code: str) -> tuple[bytes, list[dict[str, Any]], float]:
    """Synthesize a paragraph using Google Translate TTS MP3 (for Punjabi `pa`)."""
    sub_chunks = _split_gtts_chunks(text)
    audio_out = bytearray()
    words_out: list[dict[str, Any]] = []
    offset = 0.0

    for sc in sub_chunks:
        resp = _GTTS_SESSION.get(
            "https://translate.google.com/translate_tts",
            params={"ie": "UTF-8", "tl": lang_code, "client": "tw-ob", "q": sc},
            timeout=12,
        )
        if resp.status_code != 200 or not resp.content:
            raise RuntimeError(f"Google TTS failed for '{lang_code}' (HTTP {resp.status_code})")
        chunk_bytes = _strip_id3(resp.content) if audio_out else resp.content
        dur = get_mp3_duration(resp.content)
        audio_out.extend(chunk_bytes)
        words_out.extend(_proportional_word_timings(sc.split(), offset, dur))
        offset += dur

    return bytes(audio_out), words_out, offset


async def synthesize_paragraphs(
    paragraphs: list[dict[str, Any]],
    lang_info: dict[str, Any],
    voice_id: str,
    speed: float = 1.0,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> tuple[bytes, list[dict[str, Any]], float]:
    """Synthesize structured paragraphs into one seamless MP3 with word timings.

    Each item in `paragraphs` has:
      {"page": int, "original": str, "translated": str, "spoken": str | None}
    Returns (mp3_bytes, timeline_paragraphs, total_duration_sec).
    """
    mode = lang_info.get("mode", "native_neural")
    audio_parts: list[bytes] = []
    timeline: list[dict[str, Any]] = []
    global_word_idx = 0
    cursor = 0.0
    total = len(paragraphs)

    for idx, p in enumerate(paragraphs):
        display_text = (p.get("translated") or p.get("original") or "").strip()
        if not display_text:
            continue
        display_words = display_text.split()
        if on_progress:
            on_progress(idx, total, f"Generating audio ({idx + 1}/{total})")

        if mode == "native_gtts" or voice_id.startswith("gtts-"):
            gtts_code = lang_info.get("tx_code") or "pa"
            chunk_mp3, local_words, chunk_dur = await asyncio.to_thread(_gtts_synth_paragraph, display_text, gtts_code)
            # Re-offset proportional words onto global cursor
            p_words = []
            for lw in local_words:
                p_words.append(
                    {
                        "id": global_word_idx,
                        "text": lw["text"],
                        "start": round(cursor + lw["start"], 3),
                        "end": round(cursor + lw["end"], 3),
                    }
                )
                global_word_idx += 1
        else:
            spoken_text = (p.get("spoken") or "").strip()
            if not spoken_text:
                if mode == "roman_neural":
                    tx_code = lang_info.get("tx_code") or lang_info["code"]
                    spoken_text = await asyncio.to_thread(romanize_text, display_text, tx_code)
                else:
                    spoken_text = display_text

            chunk_mp3, boundaries, chunk_dur = await _edge_synth_chunk(spoken_text, voice_id, speed)
            if mode == "roman_neural":
                # Map total spoken span smoothly across native display script words
                span_start = boundaries[0][1] if boundaries else 0.0
                span_end = (boundaries[-1][1] + boundaries[-1][2]) if boundaries else chunk_dur
                span = max(0.2, min(chunk_dur, span_end) - span_start) if chunk_dur > 0 else max(0.2, span_end - span_start)
                aligned = _proportional_word_timings(display_words, cursor + span_start, span)
            else:
                aligned = _align_word_boundaries(display_words, boundaries, cursor, chunk_dur)

            p_words = []
            for aw in aligned:
                p_words.append(
                    {
                        "id": global_word_idx,
                        "text": aw["text"],
                        "start": aw["start"],
                        "end": aw["end"],
                    }
                )
                global_word_idx += 1

        audio_parts.append(_strip_id3(chunk_mp3) if audio_parts else chunk_mp3)
        p_start = p_words[0]["start"] if p_words else round(cursor, 3)
        p_end = p_words[-1]["end"] if p_words else round(cursor + chunk_dur, 3)
        timeline.append(
            {
                "index": len(timeline),
                "page": p.get("page", 1),
                "original": p.get("original", ""),
                "translated": display_text,
                "start": p_start,
                "end": p_end,
                "words": p_words,
            }
        )
        cursor += chunk_dur

    full_mp3 = b"".join(audio_parts)
    total_dur = get_mp3_duration(full_mp3) or cursor
    return full_mp3, timeline, round(total_dur, 3)


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hrs = ms // 3_600_000
    ms %= 3_600_000
    mins = ms // 60_000
    ms %= 60_000
    secs = ms // 1000
    ms %= 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def build_srt(timeline: list[dict[str, Any]], words_per_cue: int = 8) -> str:
    """Export an SRT subtitle file synced with the generated MP3."""
    lines: list[str] = []
    cue_num = 1
    for para in timeline:
        words = para.get("words") or []
        for i in range(0, len(words), words_per_cue):
            group = words[i : i + words_per_cue]
            if not group:
                continue
            start_t = _fmt_srt_time(group[0]["start"])
            end_t = _fmt_srt_time(group[-1]["end"])
            text = " ".join(w["text"] for w in group)
            lines.append(f"{cue_num}\n{start_t} --> {end_t}\n{text}\n")
            cue_num += 1
    return "\n".join(lines)
