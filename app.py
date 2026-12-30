"""VaniRead FastAPI backend — Authenticated PDF to MP3 Translator & Word-Synced Reader."""

from __future__ import annotations

import asyncio
import hmac
import io
import re
import secrets
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import auth
import database as db
from languages import LANGUAGES, get_language
from pdf_analyzer import analyze_document
from pdf_utils import build_text_pages, ensure_sample_pdf, ensure_sample_qa_pdf, extract_pdf_pages
from translator import detect_language, translate_text
from tts_engine import build_srt, synthesize_paragraphs

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
AUDIO_DIR = DATA_DIR / "audio"
STATIC_DIR = BASE_DIR / "static"
SAMPLE_PDF_PATH = DATA_DIR / "sample_misty_hills.pdf"
SAMPLE_QA_PDF_PATH = DATA_DIR / "sample_question_paper.pdf"
DB_PATH = DATA_DIR / "vaniread.db"

for d in (DATA_DIR, AUDIO_DIR, STATIC_DIR):
    d.mkdir(parents=True, exist_ok=True)

db.init_db(DB_PATH)
auth.init_auth_secret(DATA_DIR)

app = FastAPI(
    title="VaniRead",
    description="Authenticated PDF to MP3 Audio Converter & Translator for All Indian Languages",
)

# In-memory live progress tracker keyed by job_id (always includes owner user_id!)
JOBS: dict[str, dict[str, Any]] = {}


def _safe_filename(name: str, fallback: str = "vaniread_audio") -> str:
    stem = re.sub(r"\.(pdf|mp3|txt|srt|zip)$", "", name.strip(), flags=re.IGNORECASE)
    stem = re.sub(r"[^\w\s-]", "", stem, flags=re.UNICODE).strip()
    stem = re.sub(r"[\s_-]+", "_", stem)
    return (stem[:60] or fallback)


def _store_doc(user_id: str, title: str, pages: list[dict[str, Any]], source_kind: str = "pdf") -> dict[str, Any]:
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
    db.save_document(user_id, doc_record)
    return {k: v for k, v in doc_record.items() if k != "pages"} | {
        "page_summaries": [{"page": p["page"], "word_count": p["word_count"]} for p in pages]
    }


def _should_translate(src_code: str, target_info: dict[str, Any], user_wants_translate: bool) -> bool:
    if not user_wants_translate:
        return False
    tx_code = target_info.get("tx_code")
    if not tx_code:
        return False
    src_base = (src_code or "en").split("-")[0].lower()
    tgt_base = tx_code.split("-")[0].lower()
    return src_base != tgt_base


# ---------- Request Models ----------

class RegisterRequest(BaseModel):
    login_id: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=60)


class LoginRequest(BaseModel):
    login_id: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)


class TextUploadRequest(BaseModel):
    title: str = Field(default="Pasted Document", max_length=120)
    text: str = Field(min_length=1, max_length=120_000)


class SectionParagraph(BaseModel):
    page: int = 1
    text: str


class SectionPayload(BaseModel):
    title: str = Field(default="Section", max_length=160)
    paragraphs: list[SectionParagraph] = Field(default_factory=list)


class AnalyzeRequest(BaseModel):
    doc_id: str


class ConvertRequest(BaseModel):
    doc_id: str
    target_lang: str = "kn"
    voice_id: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    page_from: int = Field(default=1, ge=1)
    page_to: int | None = Field(default=None, ge=1)
    translate: bool = True
    mode: str = Field(default="full")  # "full" | "separate"
    sections: list[SectionPayload] | None = None


class HistoryUpdateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


# ---------- Static Shell ----------

@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/languages")
async def list_languages() -> JSONResponse:
    return JSONResponse({"languages": LANGUAGES})


# ---------- Authentication Endpoints (Login ID + Password) ----------

@app.post("/api/auth/register")
async def register(req: RegisterRequest, request: Request) -> JSONResponse:
    login_id = auth.normalize_login_id(req.login_id)
    if db.get_user_by_login_id(login_id):
        raise HTTPException(status_code=409, detail="That Login ID is already taken. Please sign in or choose a different one.")

    pw_hash = await asyncio.to_thread(auth.hash_password, req.password)
    user = db.create_user(
        user_id=uuid.uuid4().hex[:16],
        identifier=login_id,
        password_hash=pw_hash,
        display_name=req.display_name.strip(),
    )
    raw_token = secrets.token_urlsafe(32)
    db.create_session(auth.hash_token(raw_token), user["id"], time.time() + auth.SESSION_TTL_SECONDS)

    out = JSONResponse({"ok": True, "user": auth.public_user_dict(user)})
    auth.set_session_cookie(out, raw_token, request)
    return out


@app.post("/api/auth/login")
async def login(req: LoginRequest, request: Request) -> JSONResponse:
    login_id = (req.login_id or "").strip().lower()
    user = db.get_user_by_login_id(login_id)

    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid Login ID or password.")

    ok = await asyncio.to_thread(auth.verify_password, req.password, user["password_hash"])
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid Login ID or password.")

    db.touch_user_login(user["id"])
    raw_token = secrets.token_urlsafe(32)
    db.create_session(auth.hash_token(raw_token), user["id"], time.time() + auth.SESSION_TTL_SECONDS)

    out = JSONResponse({"ok": True, "user": auth.public_user_dict(user)})
    auth.set_session_cookie(out, raw_token, request)
    return out


@app.get("/api/auth/me")
async def auth_me(user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    return JSONResponse({"user": user})


@app.patch("/api/auth/profile")
async def auth_update_profile(
    req: ProfileUpdateRequest, user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
    updated = db.update_user_display_name(user["id"], req.display_name.strip())
    if not updated:
        raise HTTPException(status_code=404, detail="Account not found.")
    return JSONResponse({"user": auth.public_user_dict(updated)})


@app.post("/api/auth/logout")
async def auth_logout(request: Request) -> JSONResponse:
    token = auth.extract_session_token(request)
    if token:
        db.delete_session(auth.hash_token(token))
    out = JSONResponse({"ok": True})
    auth.clear_session_cookie(out)
    return out


# ---------- Document Endpoints (Protected) ----------

@app.post("/api/upload")
async def upload_pdf(
    file: UploadFile = File(...), user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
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
    meta = _store_doc(user["id"], Path(filename).stem, pages, source_kind="pdf")
    meta["analysis"] = await asyncio.to_thread(analyze_document, pages)
    return JSONResponse(meta)


@app.post("/api/text")
async def upload_text(
    req: TextUploadRequest, user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
    pages = build_text_pages(req.text)
    meta = _store_doc(user["id"], req.title.strip() or "Pasted Text", pages, source_kind="text")
    meta["analysis"] = await asyncio.to_thread(analyze_document, pages)
    return JSONResponse(meta)


@app.post("/api/sample")
async def load_sample(user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    path = await asyncio.to_thread(ensure_sample_pdf, SAMPLE_PDF_PATH)
    pdf_bytes = path.read_bytes()
    pages = await asyncio.to_thread(extract_pdf_pages, pdf_bytes)
    meta = _store_doc(user["id"], "Mornings in the Misty Hills", pages, source_kind="sample")
    meta["analysis"] = await asyncio.to_thread(analyze_document, pages)
    return JSONResponse(meta)


@app.post("/api/sample-qa")
async def load_sample_qa(user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    path = await asyncio.to_thread(ensure_sample_qa_pdf, SAMPLE_QA_PDF_PATH)
    pdf_bytes = path.read_bytes()
    pages = await asyncio.to_thread(extract_pdf_pages, pdf_bytes)
    meta = _store_doc(user["id"], "Science Exam Question Bank", pages, source_kind="sample_qa")
    meta["analysis"] = await asyncio.to_thread(analyze_document, pages)
    return JSONResponse(meta)


@app.post("/api/analyze")
async def analyze_doc_endpoint(
    req: AnalyzeRequest, user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
    safe_doc_id = re.sub(r"[^a-zA-Z0-9]", "", req.doc_id)
    doc = db.get_user_document(safe_doc_id, user["id"])
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    analysis = await asyncio.to_thread(analyze_document, doc["pages"])
    return JSONResponse({"analysis": analysis})


# ---------- Conversion Job Pipeline (Full PDF OR Separate Topic/Q&A MP3s) ----------

async def _build_single_track(
    track_job_id: str,
    user_id: str,
    doc: dict[str, Any],
    track_title: str,
    selected_paras: list[dict[str, Any]],
    lang_info: dict[str, Any],
    voice_id: str,
    voice_label: str,
    speed: float,
    do_tx: bool,
    src_code: str,
    batch_id: str,
    track_index: int,
    track_count: int,
    on_sub_progress: Any,
) -> dict[str, Any]:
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

    enriched: list[dict[str, Any]] = []
    total_p = len(selected_paras)
    if do_tx:
        tx_code = lang_info["tx_code"]
        roman_tx_code = lang_info.get("roman_tx_code")
        tx_provider = lang_info.get("tx_provider")
        for idx, item in enumerate(selected_paras):
            on_sub_progress(
                (idx / max(1, total_p)) * 0.45,
                f"Translating to {lang_info['name']} ({idx + 1}/{total_p})…",
            )
            translated = await asyncio.to_thread(
                translate_text, item["original"], src_code, tx_code, tx_provider
            )
            spoken = None
            if roman_tx_code:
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

    def _tts_progress(cur: int, tot: int, msg: str) -> None:
        base = 0.45 if do_tx else 0.1
        span = 0.55 if do_tx else 0.9
        on_sub_progress(base + ((cur + 1) / max(1, tot)) * span, f"{msg} in {lang_info['name']}…")

    mp3_bytes, timeline, total_dur = await synthesize_paragraphs(
        enriched,
        lang_info=lang_info,
        voice_id=voice_id,
        speed=speed,
        on_progress=_tts_progress,
    )

    if not mp3_bytes or not timeline:
        raise RuntimeError(f"Audio synthesis produced empty output for '{track_title}'.")

    audio_path = AUDIO_DIR / f"{track_job_id}.mp3"
    audio_path.write_bytes(mp3_bytes)
    file_size = len(mp3_bytes)

    pages_used = sorted({p["page"] for p in timeline})
    prefix = f"{track_index + 1:02d}_" if track_count > 1 else ""
    download_name = f"{prefix}{_safe_filename(track_title)}_{lang_info['code']}.mp3"
    result = {
        "job_id": track_job_id,
        "doc_id": doc["doc_id"],
        "batch_id": batch_id,
        "track_index": track_index,
        "track_count": track_count,
        "title": track_title,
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
        "speed": speed,
        "page_from": pages_used[0] if pages_used else 1,
        "page_to": pages_used[-1] if pages_used else 1,
        "truncated": truncated,
        "duration": total_dur,
        "file_size": file_size,
        "download_name": download_name,
        "audio_url": f"/api/audio/{track_job_id}",
        "download_url": f"/api/download/{track_job_id}",
        "srt_url": f"/api/srt/{track_job_id}",
        "zip_url": f"/api/batch/{batch_id}/zip" if track_count > 1 else None,
        "word_count": sum(len(p["words"]) for p in timeline),
        "paragraphs": timeline,
        "created_at": time.time(),
    }
    db.save_conversion(user_id, result)
    return result


async def _run_conversion_job(
    job_id: str, user_id: str, doc: dict[str, Any], req: ConvertRequest, lang_info: dict[str, Any]
) -> None:
    job = JOBS[job_id]
    try:
        src_code = (doc.get("detected_language") or {}).get("code", "en")
        do_tx = _should_translate(src_code, lang_info, req.translate)
        voices = lang_info.get("voices") or []
        valid_voice_ids = {v["id"] for v in voices}
        voice_id = req.voice_id if req.voice_id in valid_voice_ids else voices[0]["id"]
        voice_label = next((v["label"] for v in voices if v["id"] == voice_id), voice_id)

        mode = "separate" if (req.mode or "full").strip().lower() == "separate" else "full"

        # Prepare track definitions from user-selected sections OR fallback to page range
        track_defs: list[tuple[str, list[dict[str, Any]]]] = []
        if req.sections:
            cleaned_sections: list[tuple[str, list[dict[str, Any]]]] = []
            for sec in req.sections:
                paras = [
                    {"page": max(1, int(p.page)), "original": p.text.strip()}
                    for p in sec.paragraphs
                    if p.text.strip()
                ]
                if paras:
                    cleaned_sections.append((sec.title.strip() or doc["title"], paras))
            if not cleaned_sections:
                raise ValueError("Please select at least one topic or question to convert.")
            if mode == "separate":
                track_defs = cleaned_sections
            else:
                merged: list[dict[str, Any]] = []
                for _, plist in cleaned_sections:
                    merged.extend(plist)
                track_defs = [(doc["title"], merged)]
        else:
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
            track_defs = [(doc["title"], selected_paras)]

        # Cap single batch politely at 25 tracks
        track_defs = track_defs[:25]
        track_count = len(track_defs)
        batch_id = job_id if track_count > 1 else ""
        created_tracks: list[dict[str, Any]] = []

        for t_idx, (t_title, t_paras) in enumerate(track_defs):
            track_job_id = job_id if (track_count == 1 and t_idx == 0) else uuid.uuid4().hex[:12]

            def _report(frac: float, msg: str, idx: int = t_idx, title: str = t_title) -> None:
                overall = int(5 + ((idx + max(0.0, min(1.0, frac))) / max(1, track_count)) * 92)
                job["progress"] = min(98, overall)
                if track_count > 1:
                    job["stage"] = f"Audio {idx + 1}/{track_count} ({title[:34]}{'…' if len(title) > 34 else ''}) · {msg}"
                else:
                    job["stage"] = msg

            track_res = await _build_single_track(
                track_job_id=track_job_id,
                user_id=user_id,
                doc=doc,
                track_title=t_title,
                selected_paras=t_paras,
                lang_info=lang_info,
                voice_id=voice_id,
                voice_label=voice_label,
                speed=req.speed,
                do_tx=do_tx,
                src_code=src_code,
                batch_id=batch_id,
                track_index=t_idx,
                track_count=track_count,
                on_sub_progress=_report,
            )
            created_tracks.append(track_res)

        job["status"] = "done"
        job["progress"] = 100
        job["stage"] = (
            f"Created {len(created_tracks)} separate audio files!"
            if len(created_tracks) > 1
            else "Ready to listen!"
        )
        job["result"] = created_tracks[0]
        job["tracks"] = created_tracks
        job["batch_id"] = batch_id
        job["zip_url"] = f"/api/batch/{batch_id}/zip" if batch_id else None

    except Exception as exc:
        job["status"] = "error"
        job["progress"] = 0
        job["stage"] = "Conversion failed"
        job["error"] = str(exc)


@app.post("/api/convert")
async def start_conversion(
    req: ConvertRequest, user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
    safe_doc_id = re.sub(r"[^a-zA-Z0-9]", "", req.doc_id)
    doc = db.get_user_document(safe_doc_id, user["id"])
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found. Please upload it again.")

    try:
        lang_info = get_language(req.target_lang)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    src_code = (doc.get("detected_language") or {}).get("code", "en")
    if lang_info.get("mode") == "audio_only" and req.translate and src_code.split("-")[0] != lang_info["code"]:
        if src_code not in ("hi", "brx"):
            raise HTTPException(
                status_code=400,
                detail=f"Auto-translation into {lang_info['name']} isn't available yet via free translation APIs. You can still upload a {lang_info['name']} PDF and uncheck Translate to generate MP3 audio!",
            )

    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {
        "job_id": job_id,
        "user_id": user["id"],
        "status": "running",
        "progress": 5,
        "stage": "Preparing document…",
        "error": None,
        "result": None,
        "tracks": [],
        "batch_id": "",
        "zip_url": None,
    }
    asyncio.create_task(_run_conversion_job(job_id, user["id"], doc, req, lang_info))
    return JSONResponse({"job_id": job_id})


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    if safe_id in JOBS:
        job = JOBS[safe_id]
        if job.get("user_id") != user["id"]:
            raise HTTPException(status_code=404, detail="Conversion job not found.")
        return JSONResponse({k: v for k, v in job.items() if k != "user_id"})

    result = db.get_user_conversion(safe_id, user["id"])
    if result:
        batch_id = result.get("batch_id") or ""
        tracks = db.list_batch_conversions(batch_id, user["id"]) if batch_id else [result]
        return JSONResponse(
            {
                "job_id": safe_id,
                "status": "done",
                "progress": 100,
                "stage": "Ready to listen!",
                "result": result,
                "tracks": tracks,
                "batch_id": batch_id,
                "zip_url": f"/api/batch/{batch_id}/zip" if (batch_id and len(tracks) > 1) else None,
            }
        )
    raise HTTPException(status_code=404, detail="Conversion job not found.")


@app.get("/api/batch/{batch_id}")
async def get_batch(batch_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", batch_id)
    tracks = db.list_batch_conversions(safe_id, user["id"])
    if not tracks:
        raise HTTPException(status_code=404, detail="Audio playlist not found.")
    return JSONResponse(
        {
            "batch_id": safe_id,
            "tracks": tracks,
            "zip_url": f"/api/batch/{safe_id}/zip",
        }
    )


@app.get("/api/batch/{batch_id}/zip")
async def download_batch_zip(batch_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> StreamingResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", batch_id)
    tracks = db.list_batch_conversions(safe_id, user["id"])
    if not tracks:
        raise HTTPException(status_code=404, detail="Audio pack not found.")

    buf = io.BytesIO()
    added = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, tr in enumerate(tracks):
            audio_path = AUDIO_DIR / f"{tr['job_id']}.mp3"
            if not audio_path.exists():
                continue
            fname = tr.get("download_name") or f"{idx + 1:02d}_{_safe_filename(tr['title'])}.mp3"
            zf.write(audio_path, arcname=fname)
            added += 1

    if added == 0:
        raise HTTPException(status_code=404, detail="No audio files available to zip.")

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="vaniread_topics_{safe_id[:6]}.zip"'},
    )


@app.get("/api/audio/{job_id}")
async def stream_audio(job_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> FileResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    result = db.get_user_conversion(safe_id, user["id"])
    if not result:
        raise HTTPException(status_code=404, detail="Audio file not found.")
    audio_path = AUDIO_DIR / f"{safe_id}.mp3"
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio file is no longer available on disk.")
    return FileResponse(audio_path, media_type="audio/mpeg")


@app.get("/api/download/{job_id}")
async def download_audio(job_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> FileResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    result = db.get_user_conversion(safe_id, user["id"])
    if not result:
        raise HTTPException(status_code=404, detail="Audio file not found.")
    audio_path = AUDIO_DIR / f"{safe_id}.mp3"
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio file is no longer available on disk.")
    filename = result.get("download_name") or f"vaniread_{safe_id}.mp3"
    return FileResponse(audio_path, media_type="audio/mpeg", filename=filename)


@app.get("/api/srt/{job_id}")
async def download_srt(job_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> PlainTextResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    result = db.get_user_conversion(safe_id, user["id"])
    if not result:
        raise HTTPException(status_code=404, detail="Transcript not found.")
    srt_text = build_srt(result.get("paragraphs") or [])
    base = Path(result.get("download_name") or f"vaniread_{safe_id}.mp3").stem
    return PlainTextResponse(
        content=srt_text,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{base}.srt"'},
    )


# ---------- Per-User Private History (View / Edit / Delete) ----------

@app.get("/api/history")
async def get_history(user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    items = db.list_user_conversions(user["id"])
    alive = []
    for item in items:
        if (AUDIO_DIR / f"{item['job_id']}.mp3").exists():
            alive.append(item)
        else:
            db.delete_user_conversion(item["job_id"], user["id"])
    return JSONResponse({"items": alive})


@app.patch("/api/history/{job_id}")
async def edit_history_item(
    job_id: str, req: HistoryUpdateRequest, user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    new_title = req.title.strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    existing = db.get_user_conversion(safe_id, user["id"])
    if not existing:
        raise HTTPException(status_code=404, detail="History item not found.")

    lang_code = (existing.get("target_lang") or {}).get("code", "audio")
    new_download_name = f"{_safe_filename(new_title)}_{lang_code}.mp3"
    updated = db.update_user_conversion_title(safe_id, user["id"], new_title, new_download_name)
    if not updated:
        raise HTTPException(status_code=404, detail="History item not found.")
    return JSONResponse({"item": updated})


@app.delete("/api/history/{job_id}")
async def delete_history_item(job_id: str, user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9]", "", job_id)
    deleted = db.delete_user_conversion(safe_id, user["id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="History item not found.")
    audio_path = AUDIO_DIR / f"{safe_id}.mp3"
    if audio_path.exists():
        audio_path.unlink()
    JOBS.pop(safe_id, None)
    return JSONResponse({"deleted": safe_id})


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
