import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from app.config import DB_PATH

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "docs" / "schema.sql"

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()

def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()

def log_history(conn: sqlite3.Connection, doc_id: str, event: str, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO processing_history (document_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
        (doc_id, event, detail, utc_now()),
    )
