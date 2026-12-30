"""VaniRead FastAPI backend — Authenticated PDF to MP3 Translator & Word-Synced Reader."""

from __future__ import annotations

import asyncio
import hmac
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import auth
import database as db
from languages import LANGUAGES, get_language
from pdf_utils import build_text_pages, ensure_sample_pdf, extract_pdf_pages
from translator import detect_language, translate_text
from tts_engine import build_srt, synthesize_paragraphs

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
AUDIO_DIR = DATA_DIR / "audio"
STATIC_DIR = BASE_DIR / "static"
SAMPLE_PDF_PATH = DATA_DIR / "sample_misty_hills.pdf"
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
    stem = Path(name).stem if "." in name else name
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

class SendOtpRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=160)
    type: str = Field(default="email")  # "email" | "phone"


class VerifyOtpRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=160)
    type: str = Field(default="email")
    code: str = Field(min_length=6, max_length=6)
    display_name: str = Field(default="", max_length=60)


class ProfileUpdateRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)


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


class HistoryUpdateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


# ---------- Static Shell ----------

@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/languages")
async def list_languages() -> JSONResponse:
    return JSONResponse({"languages": LANGUAGES})


# ---------- Authentication Endpoints ----------

@app.get("/api/auth/config")
async def auth_config() -> JSONResponse:
    caps = auth.get_delivery_capabilities()
    return JSONResponse(caps)


@app.post("/api/auth/send-otp")
async def send_otp(req: SendOtpRequest, request: Request) -> JSONResponse:
    identifier, id_type = auth.normalize_identifier(req.identifier, req.type)
    client_ip = auth.get_client_ip(request)
    auth.check_otp_rate_limit(identifier, client_ip)

    code = auth.generate_otp_code()
    delivery = await asyncio.to_thread(auth.deliver_otp, identifier, id_type, code)

    code_hash = auth.hash_otp(identifier, code)
    db.store_otp(identifier, id_type, code_hash, client_ip, time.time() + auth.OTP_TTL_SECONDS)

    return JSONResponse(
        {
            "ok": True,
            "identifier": identifier,
            "identifier_masked": auth.mask_identifier(identifier, id_type),
            "type": id_type,
            "delivery_mode": delivery["mode"],
            "cooldown_seconds": auth.OTP_COOLDOWN_SECONDS,
            "expires_in_seconds": auth.OTP_TTL_SECONDS,
            # Returned ONLY when ALLOW_DEMO_OTP=true and no real email/SMS provider is configured
            "demo_code": delivery.get("demo_code"),
        }
    )


@app.post("/api/auth/verify-otp")
async def verify_otp(req: VerifyOtpRequest, request: Request, response: Response) -> JSONResponse:
    identifier, id_type = auth.normalize_identifier(req.identifier, req.type)
    code = re.sub(r"\D", "", req.code or "")
    if len(code) != 6:
        raise HTTPException(status_code=400, detail="Please enter the 6-digit verification code.")

    record = db.get_latest_active_otp(identifier)
    if not record:
        raise HTTPException(status_code=400, detail="No active verification code found. Please request a new code.")

    if time.time() > float(record["expires_at"]):
        db.mark_otp_used(int(record["id"]))
        raise HTTPException(status_code=400, detail="This verification code has expired. Please request a new one.")

    if int(record["attempts"]) >= auth.OTP_MAX_ATTEMPTS:
        db.mark_otp_used(int(record["id"]))
        raise HTTPException(status_code=429, detail="Too many wrong attempts. Please request a new verification code.")

    expected_hash = record["code_hash"]
    actual_hash = auth.hash_otp(identifier, code)
    if not hmac.compare_digest(expected_hash, actual_hash):
        attempts_after = int(record["attempts"]) + 1
        invalidate = attempts_after >= auth.OTP_MAX_ATTEMPTS
        db.increment_otp_attempts(int(record["id"]), invalidate=invalidate)
        remaining = max(0, auth.OTP_MAX_ATTEMPTS - attempts_after)
        msg = (
            "Wrong code. Too many attempts — please request a new code."
            if invalidate
            else f"Incorrect verification code. {remaining} attempt{'s' if remaining != 1 else ''} left."
        )
        raise HTTPException(status_code=400, detail=msg)

    db.mark_otp_used(int(record["id"]))
    user = db.upsert_user(
        user_id_if_new=uuid.uuid4().hex[:16],
        identifier=identifier,
        identifier_type=id_type,
        display_name=req.display_name.strip(),
    )
    raw_token = secrets.token_urlsafe(32)
    db.create_session(auth.hash_token(raw_token), user["id"], time.time() + auth.SESSION_TTL_SECONDS)

    out = JSONResponse(
        {
            "ok": True,
            "user": {
                "id": user["id"],
                "identifier": user["identifier"],
                "identifier_masked": auth.mask_identifier(user["identifier"], user["identifier_type"]),
                "identifier_type": user["identifier_type"],
                "display_name": user["display_name"],
            },
        }
    )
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
    return JSONResponse(
        {
            "user": {
                "id": updated["id"],
                "identifier": updated["identifier"],
                "identifier_masked": auth.mask_identifier(updated["identifier"], updated["identifier_type"]),
                "identifier_type": updated["identifier_type"],
                "display_name": updated["display_name"],
            }
        }
    )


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
    return JSONResponse(meta)


@app.post("/api/text")
async def upload_text(
    req: TextUploadRequest, user: dict[str, Any] = Depends(auth.get_current_user)
) -> JSONResponse:
    pages = build_text_pages(req.text)
    meta = _store_doc(user["id"], req.title.strip() or "Pasted Text", pages, source_kind="text")
    return JSONResponse(meta)


@app.post("/api/sample")
async def load_sample(user: dict[str, Any] = Depends(auth.get_current_user)) -> JSONResponse:
    path = await asyncio.to_thread(ensure_sample_pdf, SAMPLE_PDF_PATH)
    pdf_bytes = path.read_bytes()
    pages = await asyncio.to_thread(extract_pdf_pages, pdf_bytes)
    meta = _store_doc(user["id"], "Mornings in the Misty Hills", pages, source_kind="sample")
    return JSONResponse(meta)


# ---------- Conversion Job Pipeline (Protected & Per-User) ----------

async def _run_conversion_job(
    job_id: str, user_id: str, doc: dict[str, Any], req: ConvertRequest, lang_info: dict[str, Any]
) -> None:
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

        db.save_conversion(user_id, result)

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
        return JSONResponse(
            {"job_id": safe_id, "status": "done", "progress": 100, "stage": "Ready to listen!", "result": result}
        )
    raise HTTPException(status_code=404, detail="Conversion job not found.")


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
