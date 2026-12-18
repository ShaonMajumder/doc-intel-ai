import hashlib
import json
from pathlib import Path

from app.db import get_conn, log_history, utc_now
from app.services.llm_client import extract_invoice_fields
from app.services.parsers import parse_document
from app.services.search_index import index_document
from app.services.validator import validate_invoice


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _record_step(conn, doc_id: str, event: str, detail: str = "") -> None:
    conn.execute(
        "UPDATE documents SET updated_at = ? WHERE id = ?",
        (utc_now(), doc_id),
    )
    log_history(conn, doc_id, event, detail)
    conn.commit()


def process_document_job(doc_id: str, file_path_str: str) -> None:
    path = Path(file_path_str)
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE documents SET status = 'processing', error_message = NULL, updated_at = ? WHERE id = ?",
            (utc_now(), doc_id),
        )
        _record_step(conn, doc_id, "parsing_started", f"OCR/parse {path.name}")

        doc_row = conn.execute(
            "SELECT file_hash FROM documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        file_hash = (
            doc_row["file_hash"]
            if doc_row and doc_row["file_hash"]
            else (compute_sha256(path) if path.exists() else None)
        )

        raw_text, page_count = parse_document(path)
        conn.execute(
            "UPDATE documents SET page_count = ?, raw_text = ?, updated_at = ? WHERE id = ?",
            (page_count, raw_text, utc_now(), doc_id),
        )
        _record_step(
            conn,
            doc_id,
            "extracting_started",
            f"pages={page_count}, chars={len(raw_text or '')}",
        )

        extracted = extract_invoice_fields(raw_text)
        extracted_str = json.dumps(extracted, ensure_ascii=False)
        conn.execute(
            "UPDATE documents SET extracted_json = ?, updated_at = ? WHERE id = ?",
            (extracted_str, utc_now(), doc_id),
        )
        _record_step(conn, doc_id, "validating_started", "Running invoice rules")

        validation = validate_invoice(
            extracted,
            doc_id=doc_id,
            file_hash=file_hash,
            db_conn=conn,
        )
        issues = validation.get("issues") or []
        needs_review = 1 if validation.get("needs_review") else 0

        conn.execute("DELETE FROM validation_errors WHERE document_id = ?", (doc_id,))
        for issue in issues:
            conn.execute(
                "INSERT INTO validation_errors (document_id, rule_code, severity, message, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    doc_id,
                    issue["rule_code"],
                    issue["severity"],
                    issue["message"],
                    utc_now(),
                ),
            )
        conn.execute(
            "UPDATE documents SET needs_review = ?, updated_at = ? WHERE id = ?",
            (needs_review, utc_now(), doc_id),
        )
        _record_step(conn, doc_id, "encoding_embeddings", "Chunking & encoding vector index")

        index_document(conn, doc_id, path.name, raw_text, extracted_str)

        conn.execute(
            "UPDATE documents SET status = 'completed', page_count = ?, raw_text = ?, extracted_json = ?, needs_review = ?, error_message = NULL, updated_at = ? WHERE id = ?",
            (page_count, raw_text, extracted_str, needs_review, utc_now(), doc_id),
        )
        log_history(conn, doc_id, "completed", f"issues={len(issues)}")
        conn.commit()
    except Exception as exc:
        conn.execute(
            "UPDATE documents SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
            (str(exc), utc_now(), doc_id),
        )
        log_history(conn, doc_id, "failed", str(exc))
        conn.commit()
    finally:
        conn.close()
