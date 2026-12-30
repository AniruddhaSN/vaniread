"""VaniRead FastAPI backend — PDF to MP3 Translator & Word-Synced Reader."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from languages import LANGUAGES, get_language
from pdf_utils import build_text_pages, ensure_sample_pdf, extract_pdf_pages
from translator import detect_language, translate_text
from tts_engine import build_srt, synthesize_paragraphs

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
AUDIO_DIR = DATA_DIR / "audio"
DOCS_DIR = DATA_DIR / "docs"
JOBS_DIR = DATA_DIR / "jobs"
STATIC_DIR = BASE_DIR / "static"
SAMPLE_PDF_PATH = DATA_DIR / "sample_misty_hills.pdf"
HISTORY_FILE = DATA_DIR / "history.json"

for d in (DATA_DIR, AUDIO_DIR, DOCS_DIR, JOBS_DIR, STATIC_DIR):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="VaniRead", description="PDF to MP3 Audio Converter & Translator for All Indian Languages")

# In-memory job tracker mirrored to disk for persistence across refreshes
JOBS: dict[str, dict[str, Any]] = {}


def _load_history() -> list[dict[str, Any]]:
    if not HISTORY_FILE.exists():
        return []
    try:
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_history(items: list[dict[str, Any]]) -> None:
    HISTORY_FILE.write_text(json.dumps(items[:30], ensure_ascii=False, indent=2), encoding="utf-8")


def _safe_filename(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"[^\w\s-]", "", stem, flags=re.UNICODE).strip()
    stem = re.sub(r"[\s_-]+", "_", stem)
    return (stem[:60] or "vaniread_audio")


def _store_doc(title: str, pages: list[dict[str, Any]], source_kind: str = "pdf") -> dict[str, Any]:
    non_empty_pages = [p for p in pages if p["paragraphs"]]
    if not non_empty_pages:
        raise HTTPException(
            status_code=400,
            detail="No readable text found in this document. If it's a scanned image PDF, please paste the text directly.",
        )

    all_text = "\n\n".join(p["text"] for p in non_empty_pages)
    detected = detect_language(all_text)
    doc_id = uuid.uuid4().hex[:12]
    total_words = sum(p["word_count"] for p in non_empty_pages)
    doc_record = {
        "doc_id": doc_id,
        "title": title,
        "source_kind": source_kind,
        "page_count": len(pages),
        "readable_page_count": len(non_empty_pages),
        "word_count": total_words,
        "detected_language": detected,
        "pages": pages,
        "preview": all_text[:360] + ("…" if len(all_text) > 360 else ""),
        "created_at": time.time(),
    }
    (DOCS_DIR / f"{doc_id}.json").write_text(json.dumps(doc_record, ensure_ascii=False), encoding="utf-8")
    return {k: v for k, v in doc_record.items() if k != "pages"} | {
        "page_summaries": [
            {"page": p["page"], "word_count": p["word_count"]} for p in pages
        ]
    }


def _load_doc(doc_id: str) -> dict[str, Any]:
    path = DOCS_DIR / f"{re.sub(r'[^a-zA-Z0-9]', '', doc_id)}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Document not found. Please upload it again.")
    return json.loads(path.read_text(encoding="utf-8"))


class TextUploadRequest(BaseModel):
    title: str = Field(default="Pasted Document", max_length=120)
    text: str = Field(min_length=1, max_length=120_000)


class ConvertRequest(BaseModel):
    doc_id: str
    target_lang: str = "kn"
    voice_id: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    page_from: int = Field(default=1, ge=1)
    page_to: int | None = Field(default=None, ge=1)
    translate: bool = True


@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/languages")
async def list_languages() -> JSONResponse:
    return JSONResponse({"languages": LANGUAGES})


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)) -> JSONResponse:
    filename = file.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a valid .pdf file.")
    pdf_bytes = await file.read()
    if len(pdf_bytes) == 0:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(pdf_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large. Maximum supported PDF size is 25 MB.")
    try:
        pages = await asyncio.to_thread(extract_pdf_pages, pdf_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    meta = _store_doc(Path(filename).stem, pages, source_kind="pdf")
    return JSONResponse(meta)


@app.post("/api/text")
async def upload_text(req: TextUploadRequest) -> JSONResponse:
    pages = build_text_pages(req.text)
    meta = _store_doc(req.title.strip() or "Pasted Text", pages, source_kind="text")
    return JSONResponse(meta)


@app.post("/api/sample")
async def load_sample() -> JSONResponse:
    path = await asyncio.to_thread(ensure_sample_pdf, SAMPLE_PDF_PATH)
    pdf_bytes = path.read_bytes()
    pages = await asyncio.to_thread(extract_pdf_pages, pdf_bytes)
    meta = _store_doc("Mornings in the Misty Hills", pages, source_kind="sample")
    return JSONResponse(meta)


def _should_translate(src_code: str, target_info: dict[str, Any], user_wants_translate: bool) -> bool:
    if not user_wants_translate:
        return False
    tx_code = target_info.get("tx_code")
    if not tx_code:
        return False
    src_base = (src_code or "en").split("-")[0].lower()
    tgt_base = tx_code.split("-")[0].lower()
    return src_base != tgt_base


async def _run_conversion_job(job_id: str, doc: dict[str, Any], req: ConvertRequest, lang_info: dict[str, Any]) -> None:
    job = JOBS[job_id]
    try:
        page_from = max(1, req.page_from)
        page_to = req.page_to or doc["page_count"]
        page_to = min(doc["page_count"], max(page_from, page_to))

        selected_paras: list[dict[str, Any]] = []
        for page in doc["pages"]:
            pnum = page["page"]
            if page_from <= pnum <= page_to:
                for para in page["paragraphs"]:
                    if para.strip():
                        selected_paras.append({"page": pnum, "original": para.strip()})

        if not selected_paras:
            raise ValueError("Selected pages contain no readable text.")

        # Cap single conversion politely at ~6,000 words so audio builds swiftly
        word_budget = 6000
        trimmed_paras: list[dict[str, Any]] = []
        used_words = 0
        truncated = False
        for item in selected_paras:
            wc = len(item["original"].split())
            if used_words > 0 and used_words + wc > word_budget:
                truncated = True
                break
            trimmed_paras.append(item)
            used_words += wc
        selected_paras = trimmed_paras

        src_code = (doc.get("detected_language") or {}).get("code", "en")
        do_tx = _should_translate(src_code, lang_info, req.translate)
        voices = lang_info.get("voices") or []
        valid_voice_ids = {v["id"] for v in voices}
        voice_id = req.voice_id if req.voice_id in valid_voice_ids else voices[0]["id"]
        voice_label = next((v["label"] for v in voices if v["id"] == voice_id), voice_id)

        # Stage 1: Translate if needed
        enriched: list[dict[str, Any]] = []
        total_p = len(selected_paras)
        if do_tx:
            tx_code = lang_info["tx_code"]
            roman_tx_code = lang_info.get("roman_tx_code")
            tx_provider = lang_info.get("tx_provider")
            job["stage"] = f"Translating to {lang_info['name']}…"
            job["progress"] = 10
            for idx, item in enumerate(selected_paras):
                translated = await asyncio.to_thread(
                    translate_text, item["original"], src_code, tx_code, tx_provider
                )
                spoken = None
                if roman_tx_code:
                    # E.g. Santali Ol Chiki for display, Santali Latin for speech
                    spoken = await asyncio.to_thread(
                        translate_text, item["original"], src_code, roman_tx_code, tx_provider
                    )
                enriched.append(
                    {
                        "page": item["page"],
                        "original": item["original"],
                        "translated": translated or item["original"],
                        "spoken": spoken,
                    }
                )
                job["progress"] = 10 + int(((idx + 1) / max(1, total_p)) * 40)
                job["stage"] = f"Translating to {lang_info['name']} ({idx + 1}/{total_p})…"
        else:
            for item in selected_paras:
                enriched.append(
                    {
                        "page": item["page"],
                        "original": item["original"],
                        "translated": item["original"],
                        "spoken": None,
                    }
                )
            job["progress"] = 45

        # Stage 2: Synthesize MP3 + word timings
        job["stage"] = f"Generating {lang_info['name']} audio…"

        def _tts_progress(cur: int, tot: int, msg: str) -> None:
            job["progress"] = 50 + int(((cur + 1) / max(1, tot)) * 46)
            job["stage"] = f"{msg} in {lang_info['name']}…"

        mp3_bytes, timeline, total_dur = await synthesize_paragraphs(
            enriched,
            lang_info=lang_info,
            voice_id=voice_id,
            speed=req.speed,
            on_progress=_tts_progress,
        )

        if not mp3_bytes or not timeline:
            raise RuntimeError("Audio synthesis produced empty output.")

        audio_path = AUDIO_DIR / f"{job_id}.mp3"
        audio_path.write_bytes(mp3_bytes)
        file_size = len(mp3_bytes)

        download_name = f"{_safe_filename(doc['title'])}_{lang_info['code']}.mp3"
        result = {
            "job_id": job_id,
            "doc_id": doc["doc_id"],
            "title": doc["title"],
            "source_lang": doc.get("detected_language", {"code": "en", "name": "English"}),
            "target_lang": {
                "code": lang_info["code"],
                "name": lang_info["name"],
                "native": lang_info["native"],
                "rtl": lang_info.get("rtl", False),
                "font_class": lang_info.get("font_class", "script-latin"),
                "badge": lang_info.get("badge", ""),
                "note": lang_info.get("note", ""),
                "mode": lang_info.get("mode", ""),
            },
            "was_translated": do_tx,
            "voice_id": voice_id,
            "voice_label": voice_label,
            "speed": req.speed,
            "page_from": page_from,
            "page_to": page_to,
            "truncated": truncated,
            "duration": total_dur,
            "file_size": file_size,
            "download_name": download_name,
            "audio_url": f"/api/audio/{job_id}",
            "download_url": f"/api/download/{job_id}",
            "srt_url": f"/api/srt/{job_id}",
            "word_count": sum(len(p["words"]) for p in timeline),
            "paragraphs": timeline,
            "created_at": time.time(),
        }

        (JOBS_DIR / f"{job_id}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")

        # Update persistent history summary
        history = _load_history()
        summary = {
            "job_id": job_id,
            "title": result["title"],
            "source_lang_name": result["source_lang"]["name"],
            "target_lang_code": result["target_lang"]["code"],
            "target_lang_name": result["target_lang"]["name"],
            "target_lang_native": result["target_lang"]["native"],
            "was_translated": do_tx,
            "voice_label": voice_label,
            "duration": total_dur,
            "file_size": file_size,
            "word_count": result["word_count"],
            "created_at": result["created_at"],
        }
        history = [h for h in history if h.get("job_id") != job_id]
        history.insert(0, summary)
        _save_history(history)

        job["status"] = "done"
        job["progress"] = 100
        job["stage"] = "Ready to listen!"
        job["result"] = result

    except Exception as exc:
        job["status"] = "error"
        job["progress"] = 0
        job["stage"] = "Conversion failed"
        job["error"] = str(exc)


@app.post("/api/convert")
async def start_conversion(req: ConvertRequest) -> JSONResponse:
    doc = _load_doc(req.doc_id)
    try:
        lang_info = get_language(req.target_lang)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    src_code = (doc.get("detected_language") or {}).get("code", "en")
    if lang_info.get("mode") == "audio_only" and req.translate and src_code.split("-")[0] != lang_info["code"]:
        # Only block when user wants translation into an audio-only language from a different script
        if src_code not in ("hi", "brx"):
            raise HTTPException(
                status_code=400,
                detail=f"Auto-translation into {lang_info['name']} isn't available yet via free translation APIs. You can still upload a {lang_info['name']} PDF and uncheck Translate to generate MP3 audio!",
            )

    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {
        "job_id": job_id,
        "status": "running",
        "progress": 5,
        "stage": "Preparing document…",
        "error": None,
        "result": None,
    }
    asyncio.create_task(_run_conversion_job(job_id, doc, req, lang_info))
    return JSONResponse({"job_id": job_id})


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> JSONResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    if safe_id in JOBS:
        return JSONResponse(JOBS[safe_id])
    # Fallback to completed job stored on disk
    disk_path = JOBS_DIR / f"{safe_id}.json"
    if disk_path.exists():
        result = json.loads(disk_path.read_text(encoding="utf-8"))
        return JSONResponse(
            {"job_id": safe_id, "status": "done", "progress": 100, "stage": "Ready to listen!", "result": result}
        )
    raise HTTPException(status_code=404, detail="Conversion job not found.")


@app.get("/api/audio/{job_id}")
async def stream_audio(job_id: str) -> FileResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    audio_path = AUDIO_DIR / f"{safe_id}.mp3"
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    return FileResponse(audio_path, media_type="audio/mpeg")


@app.get("/api/download/{job_id}")
async def download_audio(job_id: str) -> FileResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    audio_path = AUDIO_DIR / f"{safe_id}.mp3"
    job_path = JOBS_DIR / f"{safe_id}.json"
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    filename = f"vaniread_{safe_id}.mp3"
    if job_path.exists():
        data = json.loads(job_path.read_text(encoding="utf-8"))
        filename = data.get("download_name") or filename
    return FileResponse(audio_path, media_type="audio/mpeg", filename=filename)


@app.get("/api/srt/{job_id}")
async def download_srt(job_id: str) -> PlainTextResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    job_path = JOBS_DIR / f"{safe_id}.json"
    if not job_path.exists():
        raise HTTPException(status_code=404, detail="Transcript not found.")
    data = json.loads(job_path.read_text(encoding="utf-8"))
    srt_text = build_srt(data.get("paragraphs") or [])
    base = Path(data.get("download_name") or f"vaniread_{safe_id}.mp3").stem
    return PlainTextResponse(
        content=srt_text,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{base}.srt"'},
    )


@app.get("/api/history")
async def get_history() -> JSONResponse:
    items = _load_history()
    # Keep only entries whose audio still exists
    alive = [h for h in items if (AUDIO_DIR / f"{h['job_id']}.mp3").exists()]
    if len(alive) != len(items):
        _save_history(alive)
    return JSONResponse({"items": alive})


@app.delete("/api/history/{job_id}")
async def delete_history_item(job_id: str) -> JSONResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    for p in (AUDIO_DIR / f"{safe_id}.mp3", JOBS_DIR / f"{safe_id}.json"):
        if p.exists():
            p.unlink()
    JOBS.pop(safe_id, None)
    history = [h for h in _load_history() if h.get("job_id") != safe_id]
    _save_history(history)
    return JSONResponse({"deleted": safe_id})


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
