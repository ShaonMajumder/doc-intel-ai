from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from app.services.search_index import index_document, search_documents

EXPECTED_CASES: list[dict[str, object]] = [
    {
        "slug": "supplier_meghna_enterprise",
        "query": "which document supplier is Meghna Enterprise Ltd",
        "expected_files": {
            "invoice_duplicate_of_valid.csv",
            "invoice_valid.csv",
            "invoice_digital_multipage.pdf",
        },
        "forbidden_files": {"corrupted_invoice.pdf", "receipt_scanned_like.pdf"},
    },
    {
        "slug": "subtotal_1000_usd",
        "query": "which document has subtotal 1000 USD",
        "expected_files": {
            "invoice_duplicate_of_valid.csv",
            "invoice_valid.csv",
            "invoice_digital_multipage.pdf",
            "invoices_multisheet.xlsx",
        },
        "forbidden_files": {"corrupted_invoice.pdf", "receipt_scanned_like.pdf"},
    },
    {
        "slug": "tax_25_bdt",
        "query": "which document has tax 25 BDT",
        "expected_files": {"receipt_scanned_like.pdf"},
        "forbidden_files": {"corrupted_invoice.pdf", "invoice_valid.csv"},
    },
    {
        "slug": "subtotal_250_bdt",
        "query": "which document has 250 BDT subtotal",
        "expected_files": {"receipt_scanned_like.pdf"},
        "forbidden_files": {"corrupted_invoice.pdf", "invoice_valid.csv"},
    },
    {
        "slug": "total_275_bdt",
        "query": "which document has 275 BDT total",
        "expected_files": {"receipt_scanned_like.pdf"},
        "forbidden_files": {"corrupted_invoice.pdf", "invoice_valid.csv"},
    },
    {
        "slug": "subtotal_300_usd_excludes_missing_currency",
        "query": "which document has subtotal 300 USD",
        "expected_files": {"invoice_poor_quality.jpg"},
        "forbidden_files": {"corrupted_invoice.pdf", "invoice_missing_fields.csv"},
    },
]

_LIVE_ENABLED = os.getenv("RUN_LIVE_8003_TESTS", "").strip() in {"1", "true", "yes", "on"}
_LIVE_BASE_URL = os.getenv("DOC_INTEL_BASE_URL", "http://127.0.0.1:8003").rstrip("/")


def _format_diag(label: str, query: str, payload: dict[str, object]) -> str:
    results = payload.get("results", [])
    files = [item.get("filename", "?") for item in results if isinstance(item, dict)]
    return (
        f"[{label}] query={query!r} count={len(files)} "
        f"filt_nc={payload.get('filtered_numeric_currency_count')} "
        f"filt_ent={payload.get('filtered_entity_count')} "
        f"filt_lex={payload.get('filtered_lexical_count')} "
        f"below={payload.get('below_threshold_count')} "
        f"files={files}"
    )


def _fetch_live_hybrid(query: str) -> dict[str, object]:
    url = f"{_LIVE_BASE_URL}/api/search?q={quote(query)}&mode=hybrid"
    with urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


class _BaseHybridQueryCase(unittest.TestCase):
    case_index: int = 0

    def setUp(self) -> None:
        self._old_env = {
            k: os.environ.get(k)
            for k in (
                "LLM_EMBEDDING_URL",
                "LLM_EMBEDDING_MODEL",
                "ST_EMBED_MODEL",
                "HYBRID_MIN_SCORE",
                "HYBRID_STRICT_NUMERIC_CURRENCY",
                "HYBRID_STRICT_ENTITY",
                "HYBRID_MIN_LEXICAL",
                "SEARCH_EXCLUDE_FAILED",
            )
        }
        os.environ["LLM_EMBEDDING_URL"] = ""
        os.environ["LLM_EMBEDDING_MODEL"] = ""
        os.environ["ST_EMBED_MODEL"] = "nonexistent-offline-test"
        os.environ["HYBRID_MIN_SCORE"] = "0.25"
        os.environ["HYBRID_STRICT_NUMERIC_CURRENCY"] = "1"
        os.environ["HYBRID_STRICT_ENTITY"] = "1"
        os.environ["HYBRID_MIN_LEXICAL"] = "0.34"
        os.environ["SEARCH_EXCLUDE_FAILED"] = "1"

        self._tmp = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp.name) / "test_search.db"
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE documents (
                id TEXT PRIMARY KEY,
                filename TEXT,
                file_ext TEXT,
                file_hash TEXT,
                status TEXT,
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

        docs = [
            (
                "doc-1",
                "invoice_valid.csv",
                ".csv",
                "completed",
                1,
                1,
                "INV-5001 Meghna Enterprise Ltd subtotal 1000.0 tax 150.0 total 1150.0 USD",
                json.dumps(
                    {
                        "invoice_number": "INV-5001",
                        "supplier_name": "Meghna Enterprise Ltd",
                        "subtotal": 1000.0,
                        "tax": 150.0,
                        "total": 1150.0,
                        "currency": "USD",
                    }
                ),
            ),
            (
                "doc-2",
                "invoice_duplicate_of_valid.csv",
                ".csv",
                "completed",
                1,
                1,
                "INV-5001 Meghna Enterprise Ltd subtotal 1000.0 tax 150.0 total 1150.0 USD duplicate",
                json.dumps(
                    {
                        "invoice_number": "INV-5001",
                        "supplier_name": "Meghna Enterprise Ltd",
                        "subtotal": 1000.0,
                        "tax": 150.0,
                        "total": 1150.0,
                        "currency": "USD",
                    }
                ),
            ),
            (
                "doc-3",
                "invoice_digital_multipage.pdf",
                ".pdf",
                "completed",
                3,
                0,
                "INV-5001 Meghna Enterprise Ltd subtotal 1000.0 tax 150.0 total 1150.0 USD",
                json.dumps(
                    {
                        "invoice_number": "INV-5001",
                        "supplier_name": "Meghna Enterprise Ltd",
                        "subtotal": 1000.0,
                        "tax": 150.0,
                        "total": 1150.0,
                        "currency": "USD",
                    }
                ),
            ),
            (
                "doc-4",
                "invoices_multisheet.xlsx",
                ".xlsx",
                "completed",
                2,
                1,
                "Sheet1 subtotal 1000.0 USD Sheet2 total 1150.0 USD",
                json.dumps({"subtotal": 1000.0, "total": 1150.0, "currency": "USD"}),
            ),
            (
                "doc-5",
                "receipt_scanned_like.pdf",
                ".pdf",
                "completed",
                1,
                1,
                "REC-5002 Padma Logistics subtotal 250.0 tax 25.0 total 275.0 BDT",
                json.dumps(
                    {
                        "receipt_number": "REC-5002",
                        "supplier_name": "Padma Logistics",
                        "subtotal": 250.0,
                        "tax": 25.0,
                        "total": 275.0,
                        "currency": "BDT",
                    }
                ),
            ),
            (
                "doc-6",
                "invoice_poor_quality.jpg",
                ".jpg",
                "completed",
                1,
                1,
                "INV5006 Bengal Cloud Services subtotal 300.0 tax 120.0 total 920.0 USD",
                json.dumps(
                    {
                        "invoice_number": "INV5006",
                        "supplier_name": "Bengal Cloud Services",
                        "subtotal": 300.0,
                        "tax": 120.0,
                        "total": 920.0,
                        "currency": "USD",
                    }
                ),
            ),
            (
                "doc-7",
                "invoice_missing_fields.csv",
                ".csv",
                "completed",
                1,
                1,
                "INV-5004 Karnaphuli Parts subtotal 300.0 tax 30.0 total null",
                json.dumps(
                    {
                        "invoice_number": "INV-5004",
                        "supplier_name": "Karnaphuli Parts",
                        "subtotal": 300.0,
                        "tax": 30.0,
                        "total": None,
                        "currency": None,
                    }
                ),
            ),
            ("doc-8", "corrupted_invoice.pdf", ".pdf", "failed", 0, 0, "", "{}"),
        ]

        for doc_id, filename, ext, status, pages, review, raw_text, extracted_json in docs:
            self.conn.execute(
                """
                INSERT INTO documents (
                    id, filename, file_ext, status, page_count, needs_review,
                    raw_text, extracted_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (doc_id, filename, ext, status, pages, review, raw_text, extracted_json),
            )
            index_document(self.conn, doc_id, filename, raw_text, extracted_json)
        self.conn.commit()

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _assert_case(self, label: str, fetcher) -> None:
        case = EXPECTED_CASES[self.case_index]
        query = str(case["query"])
        expected = set(case["expected_files"])  # type: ignore[arg-type]
        forbidden = set(case["forbidden_files"])  # type: ignore[arg-type]

        payload = fetcher(query)
        line = _format_diag(label, query, payload)
        print(line)
        files = {item["filename"] for item in payload.get("results", [])}
        self.assertIn("filtered_entity_count", payload, line)
        self.assertTrue(expected.issubset(files), f"{line} | missing={sorted(expected - files)}")
        self.assertFalse(files & forbidden, f"{line} | forbidden={sorted(files & forbidden)}")


def _make_offline_test(idx: int):
    def test_method(self: _BaseHybridQueryCase) -> None:
        self.case_index = idx
        self._assert_case("offline", lambda q: search_documents(self.conn, q, mode="hybrid"))

    return test_method


def _make_live_test(idx: int):
    @unittest.skipUnless(
        _LIVE_ENABLED,
        "Set RUN_LIVE_8003_TESTS=1 to verify live server on http://127.0.0.1:8003",
    )
    def test_method(self: _BaseHybridQueryCase) -> None:
        self.case_index = idx
        self._assert_case("live", _fetch_live_hybrid)

    return test_method


class TestHybridQueriesOffline(_BaseHybridQueryCase):
    pass


class TestHybridQueriesLive8003(_BaseHybridQueryCase):
    pass


for _i, _case in enumerate(EXPECTED_CASES):
    _slug = str(_case["slug"])
    setattr(TestHybridQueriesOffline, f"test_{_slug}", _make_offline_test(_i))
    setattr(TestHybridQueriesLive8003, f"test_{_slug}", _make_live_test(_i))


if __name__ == "__main__":
    unittest.main()
