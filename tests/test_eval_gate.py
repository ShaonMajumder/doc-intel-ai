from __future__ import annotations

import json
from pathlib import Path

from scripts.evaluate import evaluate


def test_eval_output_schema_and_rates(tmp_path: Path) -> None:
    golden = {
        "version": "1.0.0",
        "documents": [
            {
                "filename": "invoice_digital_multipage.pdf",
                "expected_status": "completed",
                "expected_needs_review": False,
                "expected_fields": {"invoice_number": "INV-5001", "total": 100.0},
            },
            {
                "filename": "corrupted_invoice.pdf",
                "expected_status": "failed",
                "expected_needs_review": True,
                "expected_fields": {},
            },
        ],
        "queries": [
            {
                "query": "INV-5001 Meghna Enterprise",
                "mode": "hybrid",
                "expected_top1": "invoice_digital_multipage.pdf",
                "forbidden_docs": ["corrupted_invoice.pdf"],
            }
        ],
    }
    golden_path = tmp_path / "golden.json"
    golden_path.write_text(json.dumps(golden), encoding="utf-8")

    db_path = tmp_path / "doc_intelligence.db"
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE documents (id TEXT, filename TEXT, status TEXT, needs_review INTEGER, extracted_json TEXT, error TEXT)"
    )
    conn.execute(
        "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)",
        (
            "1",
            "invoice_digital_multipage.pdf",
            "completed",
            0,
            json.dumps({"invoice_number": "INV-5001", "total": 100.0}),
            None,
        ),
    )
    conn.execute(
        "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)",
        ("2", "corrupted_invoice.pdf", "failed", 1, None, "EOF marker missing"),
    )
    conn.commit()
    conn.close()

    obs_path = tmp_path / "observability.jsonl"
    obs_path.write_text(
        json.dumps({"filename": "invoice_digital_multipage.pdf", "duration_ms": 420.0})
        + "\n"
        + json.dumps({"filename": "corrupted_invoice.pdf", "duration_ms": 35.0})
        + "\n",
        encoding="utf-8",
    )

    report = evaluate(
        golden_path=golden_path,
        db_path=db_path,
        obs_path=obs_path,
        latency_budget_ms=2500.0,
    )

    ext = report["extraction_metrics"]
    assert ext["dataset_total_docs"] == 2
    assert ext["completed_docs"] == 1
    assert ext["failed_docs"] == 1
    assert ext["document_success_rate"] == 0.5
    assert ext["document_failure_rate"] == 0.5
    assert ext["processing_time_avg_ms"] == 227.5
    assert any(d["filename"] == "corrupted_invoice.pdf" for d in report["documents"])
    assert report["gate_passed"] is True
