from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db as db_mod
from app.db import get_conn, init_db
from app.services.observability import obs, probe_dependencies
from app.services.parsers import parse_document
from app.services.search_index import (
    ensure_search_tables,
    index_document,
    reindex_all_embeddings,
    search_documents,
)
from app.services.validator import validate_invoice
from app.services.worker import process_document_job

ALLOWED_EXTS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".xlsx",
    ".xls",
    ".csv",
}


class CorrectionPayload(BaseModel):
    extracted: dict[str, Any]
    note: str | None = None
    clear_needs_review: bool = False


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _data_dir() -> Path:
    return _project_root() / "data"


def _uploads_dir() -> Path:
    return _data_dir() / "uploads"


def _static_dir() -> Path:
    return Path(__file__).resolve().parent / "static"


def _db_path() -> Path:
    env_db = os.getenv("DB_PATH")
    return Path(env_db) if env_db else (_data_dir() / "doc_intelligence.db")


def _utc_now() -> str:
    fn = getattr(db_mod, "utc_now", None)
    if callable(fn):
        return fn()
    return datetime.now(timezone.utc).isoformat()


def _log_history(conn: Any, doc_id: str, event: str, detail: str = "") -> None:
    fn = getattr(db_mod, "log_history", None)
    if callable(fn):
        fn(conn, doc_id, event, detail)
        return
    try:
        conn.execute(
            "INSERT INTO processing_history (document_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
            (doc_id, event, detail, _utc_now()),
        )
    except Exception:
        pass


def _table_columns(conn: Any, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r["name"] for r in rows}


def _resolve_stored_path(doc: Any, doc_cols: set[str]) -> Path:
    doc_id = doc["id"]
    ext = doc["file_ext"] or ""
    if "file_path" in doc_cols and doc["file_path"]:
        p = Path(doc["file_path"])
        if p.exists():
            return p
    return _uploads_dir() / f"{doc_id}{ext}"


def _close_db_singletons() -> None:
    for attr in ("_conn", "conn", "_connection", "connection"):
        obj = getattr(db_mod, attr, None)
        if obj is not None and hasattr(obj, "close"):
            try:
                obj.close()
            except Exception:
                pass
            try:
                setattr(db_mod, attr, None)
            except Exception:
                pass


def _load_history(conn: Any, doc_id: str) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(
            "SELECT event, detail, created_at FROM processing_history WHERE document_id = ? ORDER BY id ASC",
            (doc_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def _derive_stage(
    status: str,
    history: list[dict[str, Any]],
    error_message: str | None = None,
) -> tuple[str, str]:
    status_l = (status or "").lower()
    if status_l == "completed":
        return "completed", "Extraction, validation & indexing complete"
    if status_l == "failed":
        return "failed", error_message or "Processing failed"

    if history:
        last = history[-1]
        ev = (last.get("event") or "").lower()
        detail = last.get("detail") or ""
        if "embed" in ev or "index" in ev or "encod" in ev:
            return "encoding", detail or "Encoding embeddings & FTS index"
        if "validat" in ev:
            return "validating", detail or "Running invoice validation rules"
        if "extract" in ev or "llm" in ev:
            return "extracting", detail or "Extracting structured fields via LLM"
        if "ocr" in ev or "pars" in ev:
            return "parsing", detail or "Parsing document / running OCR"
        if "reprocess" in ev:
            return "queued", detail or "Re-queued for processing"
        if "upload" in ev:
            return "queued", detail or "Uploaded; waiting for worker"

    if status_l == "processing":
        return "parsing", "Worker active — parsing document"
    return "queued", "Queued for background processing"


app = FastAPI(title="AI Document Intelligence System", version="1.0.0")

static_dir = _static_dir()
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        dt = (time.perf_counter() - t0) * 1000
        obs.record_http(request.method, request.url.path, 500, dt)
        raise
    dt = (time.perf_counter() - t0) * 1000
    obs.record_http(request.method, request.url.path, response.status_code, dt)
    response.headers["X-Response-Time-Ms"] = f"{dt:.2f}"
    return response


@app.on_event("startup")
def on_startup() -> None:
    _data_dir().mkdir(parents=True, exist_ok=True)
    _uploads_dir().mkdir(parents=True, exist_ok=True)
    init_db()
    conn = get_conn()
    try:
        ensure_search_tables(conn)
        conn.commit()
    finally:
        conn.close()


@app.get("/")
def root():
    index_file = _static_dir() / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"status": "ok", "message": "index.html not found"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/observability")
def api_observability(recent: int = Query(default=40, ge=1, le=200)):
    snap = obs.snapshot(recent_limit=recent)
    snap["dependencies"] = probe_dependencies()
    return snap


@app.get("/api/observability/metrics", response_class=PlainTextResponse)
def api_observability_metrics():
    return obs.to_prometheus(probe_dependencies())


@app.get("/observability", response_class=HTMLResponse)
def observability_ui():
    return """<!doctype html>
<html><head><meta charset="utf-8"><title>Observability</title>
<style>body{font-family:system-ui,sans-serif;margin:24px;background:#0f172a;color:#e2e8f0}
pre{background:#1e293b;padding:16px;border-radius:8px;overflow:auto}</style></head>
<body><h2>doc-intel-ai Observability (:8000 / :8080 / :8081)</h2>
<button onclick="load()">Refresh</button>
<pre id="out">Loading...</pre>
<script>
async function load(){
  const r = await fetch('/api/observability?recent=25');
  document.getElementById('out').textContent = JSON.stringify(await r.json(), null, 2);
}
load(); setInterval(load, 5000);
</script></body></html>"""


@app.post("/api/documents/upload")
async def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
):
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    uploads_dir = _uploads_dir()
    uploads_dir.mkdir(parents=True, exist_ok=True)

    conn = get_conn()
    doc_cols = _table_columns(conn, "documents")
    uploaded: list[dict[str, Any]] = []

    try:
        for upload in files:
            original_name = Path(upload.filename or "upload.bin").name
            ext = Path(original_name).suffix.lower()
            if ext not in ALLOWED_EXTS:
                raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")

            doc_id = str(uuid.uuid4())
            stored_path = uploads_dir / f"{doc_id}{ext}"

            hasher = hashlib.sha256()
            size_bytes = 0
            with stored_path.open("wb") as out:
                while True:
                    chunk = await upload.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    hasher.update(chunk)
                    size_bytes += len(chunk)

            file_hash = hasher.hexdigest()
            now = _utc_now()

            insert_cols = ["id", "filename", "file_ext", "status", "needs_review", "created_at", "updated_at"]
            insert_vals: list[Any] = [doc_id, original_name, ext, "queued", 0, now, now]

            if "file_hash" in doc_cols:
                insert_cols.append("file_hash")
                insert_vals.append(file_hash)
            if "file_path" in doc_cols:
                insert_cols.append("file_path")
                insert_vals.append(str(stored_path))
            if "file_size" in doc_cols:
                insert_cols.append("file_size")
                insert_vals.append(size_bytes)
            if "size_bytes" in doc_cols:
                insert_cols.append("size_bytes")
                insert_vals.append(size_bytes)

            placeholders = ", ".join("?" for _ in insert_cols)
            conn.execute(
                f"INSERT INTO documents ({', '.join(insert_cols)}) VALUES ({placeholders})",
                insert_vals,
            )
            _log_history(conn, doc_id, "uploaded", f"{original_name} ({size_bytes} bytes)")
            conn.commit()

            background_tasks.add_task(process_document_job, doc_id, str(stored_path))
            uploaded.append({"id": doc_id, "filename": original_name, "status": "queued", "stage": "queued"})
    finally:
        conn.close()

    return {"uploaded": uploaded}


@app.get("/api/documents")
def list_documents(
    status: str | None = None,
    needs_review: int | None = None,
):
    conn = get_conn()
    try:
        sql = """
            SELECT id, filename, file_ext, status, page_count, needs_review, error_message, created_at
            FROM documents
            WHERE 1=1
        """
        params: list[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if needs_review is not None:
            sql += " AND needs_review = ?"
            params.append(int(needs_review))
        sql += " ORDER BY created_at DESC"
        rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            history = _load_history(conn, item["id"])
            stage, stage_detail = _derive_stage(item["status"], history, item.get("error_message"))
            item["stage"] = stage
            item["stage_detail"] = stage_detail
            results.append(item)
        return results
    finally:
        conn.close()


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str):
    conn = get_conn()
    try:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")

        errs = conn.execute(
            "SELECT rule_code, severity, message, created_at FROM validation_errors WHERE document_id = ? ORDER BY id ASC",
            (doc_id,),
        ).fetchall()

        history = _load_history(conn, doc_id)

        extracted_obj: dict[str, Any] = {}
        if doc["extracted_json"]:
            try:
                parsed = json.loads(doc["extracted_json"])
                if isinstance(parsed, dict):
                    extracted_obj = parsed
            except Exception:
                extracted_obj = {}

        stage, stage_detail = _derive_stage(doc["status"], history, doc["error_message"])
        payload = dict(doc)
        payload["stage"] = stage
        payload["stage_detail"] = stage_detail
        payload["extracted"] = extracted_obj
        payload["validation_errors"] = [dict(e) for e in errs]
        payload["history"] = history
        return payload
    finally:
        conn.close()


@app.get("/api/documents/{doc_id}/events")
async def stream_document_events(doc_id: str, request: Request):
    async def event_generator():
        last_signature = ""
        idle_ticks = 0
        while True:
            if await request.is_disconnected():
                break

            conn = get_conn()
            try:
                doc = conn.execute(
                    "SELECT id, status, page_count, needs_review, error_message, updated_at FROM documents WHERE id = ?",
                    (doc_id,),
                ).fetchone()
                if not doc:
                    yield f"event: error\ndata: {json.dumps({'detail': 'not found'})}\n\n"
                    break

                history = _load_history(conn, doc_id)
                stage, stage_detail = _derive_stage(doc["status"], history, doc["error_message"])
                payload = {
                    "id": doc["id"],
                    "status": doc["status"],
                    "stage": stage,
                    "stage_detail": stage_detail,
                    "page_count": doc["page_count"],
                    "needs_review": bool(doc["needs_review"]),
                    "error_message": doc["error_message"],
                    "history": history[-12:],
                }
            finally:
                conn.close()

            sig = json.dumps(payload, sort_keys=True)
            if sig != last_signature:
                last_signature = sig
                idle_ticks = 0
                yield f"data: {sig}\n\n"
            else:
                idle_ticks += 1
                if idle_ticks % 15 == 0:
                    yield ": keepalive\n\n"

            if payload["status"] in {"completed", "failed"} and idle_ticks >= 3:
                break

            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/documents/{doc_id}/ocr-verify")
def verify_ocr(doc_id: str, persist: bool = True):
    conn = get_conn()
    try:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")

        doc_cols = _table_columns(conn, "documents")
        stored_path = _resolve_stored_path(doc, doc_cols)
        if not stored_path.exists():
            raise HTTPException(status_code=404, detail="Stored source file is missing on disk.")

        raw_text, page_count = parse_document(stored_path)
        chars = len(raw_text or "")
        alnum_chars = sum(ch.isalnum() for ch in (raw_text or ""))

        if persist:
            conn.execute(
                "UPDATE documents SET raw_text = ?, page_count = ?, updated_at = ? WHERE id = ?",
                (raw_text, page_count, _utc_now(), doc_id),
            )
            _log_history(conn, doc_id, "encoding_embeddings", f"chars={chars}, alnum={alnum_chars}")
            index_document(conn, doc_id, doc["filename"], raw_text, doc["extracted_json"] or "{}")
            _log_history(conn, doc_id, "ocr_verified", f"chars={chars}, alnum={alnum_chars}")
            conn.commit()

        return {
            "id": doc_id,
            "filename": doc["filename"],
            "file_ext": doc["file_ext"],
            "page_count": page_count,
            "char_count": chars,
            "alnum_count": alnum_chars,
            "is_readable": alnum_chars >= 5,
            "raw_text": raw_text,
        }
    finally:
        conn.close()


@app.post("/api/documents/{doc_id}/corrections")
def save_corrections(doc_id: str, body: CorrectionPayload):
    conn = get_conn()
    try:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")

        doc_cols = _table_columns(conn, "documents")
        file_hash = doc["file_hash"] if "file_hash" in doc_cols else None

        validation = validate_invoice(
            body.extracted,
            doc_id=doc_id,
            file_hash=file_hash,
            db_conn=conn,
        )
        issues = validation.get("issues") or []
        needs_review = 0 if body.clear_needs_review else (1 if validation.get("needs_review") else 0)

        conn.execute("DELETE FROM validation_errors WHERE document_id = ?", (doc_id,))
        for issue in issues:
            conn.execute(
                "INSERT INTO validation_errors (document_id, rule_code, severity, message, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    doc_id,
                    issue["rule_code"],
                    issue["severity"],
                    issue["message"],
                    _utc_now(),
                ),
            )

        extracted_str = json.dumps(body.extracted, ensure_ascii=False)
        conn.execute(
            "UPDATE documents SET extracted_json = ?, needs_review = ?, updated_at = ? WHERE id = ?",
            (extracted_str, needs_review, _utc_now(), doc_id),
        )
        _log_history(conn, doc_id, "encoding_embeddings", "Re-encoding after manual correction")
        index_document(conn, doc_id, doc["filename"], doc["raw_text"] or "", extracted_str)
        _log_history(conn, doc_id, "manual_correction", body.note or "Updated extracted fields")
        conn.commit()

        return {
            "id": doc_id,
            "needs_review": bool(needs_review),
            "validation": validation,
        }
    finally:
        conn.close()


@app.post("/api/documents/{doc_id}/reprocess")
def reprocess_document(doc_id: str, background_tasks: BackgroundTasks):
    conn = get_conn()
    try:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")

        doc_cols = _table_columns(conn, "documents")
        stored_path = _resolve_stored_path(doc, doc_cols)
        if not stored_path.exists():
            raise HTTPException(status_code=400, detail="Stored source file is missing on disk.")

        conn.execute(
            "UPDATE documents SET status = 'queued', error_message = NULL, updated_at = ? WHERE id = ?",
            (_utc_now(), doc_id),
        )
        _log_history(conn, doc_id, "reprocess_queued", stored_path.name)
        conn.commit()

        background_tasks.add_task(process_document_job, doc_id, str(stored_path))
        return {"id": doc_id, "status": "queued", "stage": "queued"}
    finally:
        conn.close()


@app.get("/api/search")
def api_search(
    q: str = Query(default=""),
    mode: str = Query(default="hybrid"),
    status: str | None = Query(default=None),
    needs_review: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    conn = get_conn()
    try:
        return search_documents(
            conn,
            q,
            mode=mode,
            status=status,
            needs_review=needs_review,
            limit=limit,
        )
    finally:
        conn.close()


@app.post("/api/admin/reindex-embeddings")
def admin_reindex_embeddings(only_mismatched: bool = False):
    conn = get_conn()
    try:
        return reindex_all_embeddings(conn, only_mismatched=only_mismatched)
    finally:
        conn.close()


@app.post("/api/admin/clean")
def admin_clean(backup: bool = True):
    data_dir = _data_dir()
    uploads_dir = _uploads_dir()
    db_path = _db_path()
    data_dir.mkdir(parents=True, exist_ok=True)

    backup_file = None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    try:
        conn = get_conn()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass

    _close_db_singletons()

    if backup and db_path.exists():
        bak_path = data_dir / f"{db_path.name}.bak_{stamp}"
        shutil.copy2(db_path, bak_path)
        backup_file = bak_path.name

    removed_db_files: list[str] = []
    for candidate in data_dir.glob(f"{db_path.name}*"):
        if ".bak_" in candidate.name:
            continue
        try:
            candidate.unlink()
            removed_db_files.append(candidate.name)
        except PermissionError as exc:
            raise HTTPException(
                status_code=409,
                detail=f"Database file is locked ({candidate.name}). Try Restart first.",
            ) from exc

    removed_uploads = 0
    if uploads_dir.exists():
        for entry in uploads_dir.iterdir():
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            removed_uploads += 1
    uploads_dir.mkdir(parents=True, exist_ok=True)

    init_db()
    conn = get_conn()
    try:
        ensure_search_tables(conn)
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "cleaned",
        "backup_file": backup_file,
        "removed_db_files": removed_db_files,
        "removed_uploads": removed_uploads,
    }


@app.post("/api/admin/restart")
def admin_restart():
    root = _project_root()
    venv_python = root / ".venv" / "Scripts" / "python.exe"
    python_exe = str(venv_python) if venv_python.exists() else sys.executable
    pid = os.getpid()

    host = os.getenv("UVICORN_HOST", "127.0.0.1")
    port = os.getenv("UVICORN_PORT", "8000")

    cmd = (
        f"timeout /t 1 /nobreak >nul & "
        f"taskkill /PID {pid} /F >nul 2>&1 & "
        f'start "doc-intel-ai_API" /D "{root}" "{python_exe}" -m uvicorn app.main:app --host {host} --port {port}'
    )

    def _spawn_restart() -> None:
        time.sleep(0.25)
        subprocess.Popen(
            ["cmd.exe", "/c", cmd],
            cwd=str(root),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
            close_fds=True,
        )

    threading.Thread(target=_spawn_restart, daemon=True).start()
    return {"status": "restarting", "pid": pid}
