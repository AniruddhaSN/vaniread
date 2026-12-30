"""SQLite persistence layer for VaniRead users (Login ID + Password), sessions, documents, and per-user history."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

_DB_LOCK = threading.Lock()
_DB_PATH: Path | None = None


def init_db(db_path: Path) -> None:
    """Initialize SQLite database and safely migrate existing tables if needed."""
    global _DB_PATH
    _DB_PATH = db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                identifier TEXT NOT NULL UNIQUE,
                identifier_type TEXT NOT NULL DEFAULT 'login_id',
                display_name TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                last_login_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                source_kind TEXT NOT NULL,
                page_count INTEGER NOT NULL,
                readable_page_count INTEGER NOT NULL,
                word_count INTEGER NOT NULL,
                detected_language_json TEXT NOT NULL,
                pages_json TEXT NOT NULL,
                preview TEXT NOT NULL,
                created_at REAL NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_docs_user ON documents(user_id);

            CREATE TABLE IF NOT EXISTS conversions (
                job_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                doc_id TEXT,
                title TEXT NOT NULL,
                source_lang_name TEXT NOT NULL,
                target_lang_code TEXT NOT NULL,
                target_lang_name TEXT NOT NULL,
                target_lang_native TEXT NOT NULL,
                was_translated INTEGER NOT NULL,
                voice_label TEXT NOT NULL,
                duration REAL NOT NULL,
                file_size INTEGER NOT NULL,
                word_count INTEGER NOT NULL,
                download_name TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                batch_id TEXT NOT NULL DEFAULT '',
                track_index INTEGER NOT NULL DEFAULT 0,
                track_count INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_conv_user_created ON conversions(user_id, created_at DESC);
            """
        )

        # Safe migrations for any pre-existing database
        schema_row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        schema_sql = (schema_row["sql"] or "") if schema_row else ""
        if "CHECK(identifier_type" in schema_sql:
            conn.execute("PRAGMA foreign_keys=OFF")
            cols_old = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
            pw_col = "password_hash" if "password_hash" in cols_old else "''"
            conn.executescript(
                f"""
                CREATE TABLE users_new (
                    id TEXT PRIMARY KEY,
                    identifier TEXT NOT NULL UNIQUE,
                    identifier_type TEXT NOT NULL DEFAULT 'login_id',
                    display_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    last_login_at REAL NOT NULL
                );
                INSERT INTO users_new (id, identifier, identifier_type, display_name, password_hash, created_at, last_login_at)
                SELECT id, identifier, identifier_type, display_name, {pw_col}, created_at, last_login_at FROM users;
                DROP TABLE users;
                ALTER TABLE users_new RENAME TO users;
                """
            )
            conn.execute("PRAGMA foreign_keys=ON")
        else:
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "password_hash" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''")

        conv_cols = {row["name"] for row in conn.execute("PRAGMA table_info(conversions)").fetchall()}
        if "batch_id" not in conv_cols:
            conn.execute("ALTER TABLE conversions ADD COLUMN batch_id TEXT NOT NULL DEFAULT ''")
        if "track_index" not in conv_cols:
            conn.execute("ALTER TABLE conversions ADD COLUMN track_index INTEGER NOT NULL DEFAULT 0")
        if "track_count" not in conv_cols:
            conn.execute("ALTER TABLE conversions ADD COLUMN track_count INTEGER NOT NULL DEFAULT 1")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_conv_batch ON conversions(batch_id, track_index)")


def _connect() -> sqlite3.Connection:
    if _DB_PATH is None:
        raise RuntimeError("Database not initialized")
    conn = sqlite3.connect(str(_DB_PATH), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ---------- Users & Auth ----------

def get_user_by_login_id(identifier: str) -> dict[str, Any] | None:
    with _DB_LOCK, _connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE identifier = ?", (identifier,)).fetchone()
        return dict(row) if row else None


def create_user(
    user_id: str,
    identifier: str,
    password_hash: str,
    display_name: str = "",
) -> dict[str, Any]:
    now = time.time()
    clean_name = display_name.strip() or identifier.split("@", 1)[0][:40]
    with _DB_LOCK, _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (
                id, identifier, identifier_type, display_name, password_hash,
                created_at, last_login_at
            ) VALUES (?, ?, 'login_id', ?, ?, ?, ?)
            """,
            (user_id, identifier, clean_name, password_hash, now, now),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row)


def touch_user_login(user_id: str) -> None:
    with _DB_LOCK, _connect() as conn:
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (time.time(), user_id))


def update_user_display_name(user_id: str, display_name: str) -> dict[str, Any] | None:
    with _DB_LOCK, _connect() as conn:
        conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (display_name.strip(), user_id))
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def create_session(token_hash: str, user_id: str, expires_at: float) -> None:
    now = time.time()
    with _DB_LOCK, _connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, now, expires_at),
        )
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))


def get_session_user(token_hash: str) -> dict[str, Any] | None:
    now = time.time()
    with _DB_LOCK, _connect() as conn:
        row = conn.execute(
            """
            SELECT u.* FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (token_hash, now),
        ).fetchone()
        return dict(row) if row else None


def delete_session(token_hash: str) -> None:
    with _DB_LOCK, _connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


# ---------- Documents ----------

def save_document(user_id: str, record: dict[str, Any]) -> None:
    with _DB_LOCK, _connect() as conn:
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, user_id, title, source_kind, page_count, readable_page_count,
                word_count, detected_language_json, pages_json, preview, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["doc_id"],
                user_id,
                record["title"],
                record["source_kind"],
                record["page_count"],
                record["readable_page_count"],
                record["word_count"],
                json.dumps(record["detected_language"], ensure_ascii=False),
                json.dumps(record["pages"], ensure_ascii=False),
                record["preview"],
                record["created_at"],
            ),
        )


def get_user_document(doc_id: str, user_id: str) -> dict[str, Any] | None:
    with _DB_LOCK, _connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE doc_id = ? AND user_id = ?",
            (doc_id, user_id),
        ).fetchone()
        if not row:
            return None
        return {
            "doc_id": row["doc_id"],
            "user_id": row["user_id"],
            "title": row["title"],
            "source_kind": row["source_kind"],
            "page_count": row["page_count"],
            "readable_page_count": row["readable_page_count"],
            "word_count": row["word_count"],
            "detected_language": json.loads(row["detected_language_json"]),
            "pages": json.loads(row["pages_json"]),
            "preview": row["preview"],
            "created_at": row["created_at"],
        }


# ---------- Conversions / History ----------

def save_conversion(user_id: str, result: dict[str, Any]) -> None:
    now = time.time()
    with _DB_LOCK, _connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO conversions (
                job_id, user_id, doc_id, title, source_lang_name, target_lang_code,
                target_lang_name, target_lang_native, was_translated, voice_label,
                duration, file_size, word_count, download_name, result_json,
                created_at, updated_at, batch_id, track_index, track_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result["job_id"],
                user_id,
                result.get("doc_id"),
                result["title"],
                result["source_lang"]["name"],
                result["target_lang"]["code"],
                result["target_lang"]["name"],
                result["target_lang"]["native"],
                1 if result.get("was_translated") else 0,
                result["voice_label"],
                result["duration"],
                result["file_size"],
                result["word_count"],
                result["download_name"],
                json.dumps(result, ensure_ascii=False),
                result["created_at"],
                now,
                result.get("batch_id") or "",
                int(result.get("track_index") or 0),
                int(result.get("track_count") or 1),
            ),
        )


def list_user_conversions(user_id: str) -> list[dict[str, Any]]:
    with _DB_LOCK, _connect() as conn:
        rows = conn.execute(
            """
            SELECT job_id, title, source_lang_name, target_lang_code, target_lang_name,
                   target_lang_native, was_translated, voice_label, duration, file_size,
                   word_count, download_name, created_at, updated_at, batch_id, track_index, track_count
            FROM conversions
            WHERE user_id = ?
            ORDER BY created_at DESC, track_index ASC
            LIMIT 150
            """,
            (user_id,),
        ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["was_translated"] = bool(item["was_translated"])
            item["download_url"] = f"/api/download/{item['job_id']}"
            item["audio_url"] = f"/api/audio/{item['job_id']}"
            item["srt_url"] = f"/api/srt/{item['job_id']}"
            if item.get("batch_id") and int(item.get("track_count") or 1) > 1:
                item["zip_url"] = f"/api/batch/{item['batch_id']}/zip"
            out.append(item)
        return out


def list_batch_conversions(batch_id: str, user_id: str) -> list[dict[str, Any]]:
    if not batch_id:
        return []
    with _DB_LOCK, _connect() as conn:
        rows = conn.execute(
            """
            SELECT job_id, title, download_name, duration, file_size, word_count, track_index, track_count, result_json
            FROM conversions
            WHERE batch_id = ? AND user_id = ?
            ORDER BY track_index ASC, created_at ASC
            """,
            (batch_id, user_id),
        ).fetchall()
        out = []
        for r in rows:
            res = json.loads(r["result_json"])
            res["title"] = r["title"]
            res["download_name"] = r["download_name"]
            out.append(res)
        return out


def get_user_conversion(job_id: str, user_id: str) -> dict[str, Any] | None:
    with _DB_LOCK, _connect() as conn:
        row = conn.execute(
            "SELECT * FROM conversions WHERE job_id = ? AND user_id = ?",
            (job_id, user_id),
        ).fetchone()
        if not row:
            return None
        res = json.loads(row["result_json"])
        res["title"] = row["title"]
        res["download_name"] = row["download_name"]
        res["updated_at"] = row["updated_at"]
        return res


def update_user_conversion_title(job_id: str, user_id: str, new_title: str, new_download_name: str) -> dict[str, Any] | None:
    now = time.time()
    with _DB_LOCK, _connect() as conn:
        row = conn.execute(
            "SELECT result_json FROM conversions WHERE job_id = ? AND user_id = ?",
            (job_id, user_id),
        ).fetchone()
        if not row:
            return None
        res = json.loads(row["result_json"])
        res["title"] = new_title
        res["download_name"] = new_download_name
        conn.execute(
            """
            UPDATE conversions
            SET title = ?, download_name = ?, result_json = ?, updated_at = ?
            WHERE job_id = ? AND user_id = ?
            """,
            (new_title, new_download_name, json.dumps(res, ensure_ascii=False), now, job_id, user_id),
        )
        updated = conn.execute(
            """
            SELECT job_id, title, source_lang_name, target_lang_code, target_lang_name,
                   target_lang_native, was_translated, voice_label, duration, file_size,
                   word_count, download_name, created_at, updated_at
            FROM conversions WHERE job_id = ? AND user_id = ?
            """,
            (job_id, user_id),
        ).fetchone()
        item = dict(updated)
        item["was_translated"] = bool(item["was_translated"])
        item["download_url"] = f"/api/download/{item['job_id']}"
        item["audio_url"] = f"/api/audio/{item['job_id']}"
        item["srt_url"] = f"/api/srt/{item['job_id']}"
        return item


def delete_user_conversion(job_id: str, user_id: str) -> bool:
    with _DB_LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM conversions WHERE job_id = ? AND user_id = ?", (job_id, user_id))
        return cur.rowcount > 0
