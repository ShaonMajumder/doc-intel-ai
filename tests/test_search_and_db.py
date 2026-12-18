from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from app.services.search_index import index_document, search_documents


def _build_test_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            file_ext TEXT,
            file_hash TEXT,
            status TEXT NOT NULL,
            page_count INTEGER,
            needs_review INTEGER DEFAULT 0,
            error_message TEXT,
            raw_text TEXT,
            extracted_json TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE validation_errors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id TEXT NOT NULL,
            rule_code TEXT NOT NULL,
            severity TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE processing_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id TEXT NOT NULL,
            event TEXT NOT NULL,
            detail TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    return conn


def test_keyword_semantic_and_metadata_filtering() -> None:
    conn = _build_test_db()

    inv_json = json.dumps(
        {
            "invoice_number": "INV-5001",
            "supplier_name": "Meghna Enterprise Ltd",
            "total": 1150.0,
            "currency": "USD",
        }
    )
    conn.execute(
        """
        INSERT INTO documents (id, filename, file_ext, status, page_count, needs_review, raw_text, extracted_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "doc-1",
            "invoice_digital_multipage.pdf",
            ".pdf",
            "completed",
            2,
            1,
            "Server Rack Mount UPS Battery Module Meghna Enterprise Ltd",
            inv_json,
        ),
    )
    conn.execute(
        "INSERT INTO validation_errors (document_id, rule_code, severity, message) VALUES (?, ?, ?, ?)",
        ("doc-1", "DUPLICATE_INVOICE", "warning", "Duplicate invoice INV-5001"),
    )
    conn.execute(
        "INSERT INTO processing_history (document_id, event, detail) VALUES (?, ?, ?)",
        ("doc-1", "completed", "issues=1"),
    )
    index_document(
        conn,
        "doc-1",
        "invoice_digital_multipage.pdf",
        "Server Rack Mount UPS Battery Module",
        inv_json,
    )

    conn.execute(
        """
        INSERT INTO documents (id, filename, file_ext, status, page_count, needs_review, raw_text, extracted_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("doc-2", "notes.csv", ".csv", "failed", 1, 0, "grocery receipt", "{}"),
    )
    index_document(conn, "doc-2", "notes.csv", "grocery receipt", "{}")

    kw = search_documents(conn, "INV-5001", mode="keyword")
    assert kw["results"] and kw["results"][0]["id"] == "doc-1"

    sem = search_documents(conn, "rack mount battery power", mode="semantic")
    assert sem["results"] and sem["results"][0]["id"] == "doc-1"

    filtered = search_documents(conn, "", status="completed", needs_review=1)
    assert [r["id"] for r in filtered["results"]] == ["doc-1"]

    err_count = conn.execute(
        "SELECT COUNT(*) AS c FROM validation_errors WHERE document_id = 'doc-1'"
    ).fetchone()["c"]
    hist_count = conn.execute(
        "SELECT COUNT(*) AS c FROM processing_history WHERE document_id = 'doc-1'"
    ).fetchone()["c"]
    assert err_count == 1 and hist_count == 1


def test_semantic_persists_across_fresh_process(tmp_path: Path) -> None:
    db_file = tmp_path / "search_restart.db"
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            file_ext TEXT,
            file_hash TEXT,
            status TEXT NOT NULL,
            page_count INTEGER,
            needs_review INTEGER DEFAULT 0,
            error_message TEXT,
            raw_text TEXT,
            extracted_json TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    inv_json = json.dumps({"invoice_number": "INV-5001", "supplier_name": "Meghna Enterprise Ltd"})
    conn.execute(
        """
        INSERT INTO documents (id, filename, file_ext, status, page_count, needs_review, raw_text, extracted_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("doc-1", "invoice_digital_multipage.pdf", ".pdf", "completed", 2, 0, "Server Rack Mount UPS Battery Module", inv_json),
    )
    conn.execute(
        """
        INSERT INTO documents (id, filename, file_ext, status, page_count, needs_review, raw_text, extracted_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("doc-2", "notes.csv", ".csv", "completed", 1, 0, "grocery receipt", "{}"),
    )
    index_document(conn, "doc-1", "invoice_digital_multipage.pdf", "Server Rack Mount UPS Battery Module", inv_json)
    index_document(conn, "doc-2", "notes.csv", "grocery receipt", "{}")
    conn.commit()
    conn.close()

    code = (
        "import sqlite3; "
        "from app.services.search_index import search_documents; "
        f"c = sqlite3.connect(r'{db_file}'); c.row_factory = sqlite3.Row; "
        "res = search_documents(c, 'rack mount battery power', mode='semantic')['results']; "
        "assert res and res[0]['id'] == 'doc-1', res"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
