from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.services.parsers import parse_document

BASE_URL = os.getenv("DOCINTEL_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SAMPLE_DIR = Path(os.getenv("SAMPLE_DOCS_DIR", r"E:\localAI\agents\AI_TASK\sample_docs"))
TRUTH_PATH = Path(os.getenv("SOURCE_OF_TRUTH_PATH", str(SAMPLE_DIR / "source_of_truth.json")))
POLL_TIMEOUT_S = float(os.getenv("DOCINTEL_POLL_TIMEOUT_S", "360.0"))
EXCLUDED_FILES = {"source_of_tructh.json", "source_of_truth.json"}

_NUM_ONLY_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")

OCR_EXPECTATIONS: dict[str, list[str]] = {
    "invoice_digital_multipage.pdf": ["INV-5001", "Meghna Enterprise", "1150", "USD", "Server Rack Mount"],
    "receipt_scanned_like.pdf": ["REC-5002", "Padma Logistics", "250", "275", "BDT"],
    "receipt_scanned_like_2.pdf": ["REC-5002", "Padma Logistics", "250", "275", "BDT"],
    "invoice_valid.csv": ["INV-5001", "Meghna Enterprise Ltd", "1150.00", "USD"],
    "invoice_duplicate_of_valid.csv": ["INV-5001", "1150.00"],
    "invoice_math_mismatch.csv": ["INV-5003", "500.00", "75.00", "700.00"],
    "invoice_missing_fields.csv": ["INV-5004", "Karnaphuli Parts", "300.00"],
    "invoices_multisheet.xlsx": ["INV-5001", "1150", "Server Rack Mount", "UPS Battery Module"],
    "invoice_poor_quality.jpg": ["INV-5006", "Bengal Cloud Services", "800", "120", "920", "USD"],
    "receipt_multipage.tiff": ["REC-5007", "Bengal Cloud Services", "800", "120", "920", "USD"],
}


def _load_truth() -> dict[str, dict[str, Any]]:
    if not TRUTH_PATH.exists():
        pytest.skip(f"Source of truth not found: {TRUTH_PATH}")
    raw = TRUTH_PATH.read_text(encoding="utf-8").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        data, _ = decoder.raw_decode(raw)
    return {k: v for k, v in data.items() if k not in EXCLUDED_FILES}


def _sample_files() -> list[Path]:
    if not SAMPLE_DIR.exists():
        pytest.skip(f"Sample docs directory not found: {SAMPLE_DIR}")
    return sorted(
        p for p in SAMPLE_DIR.iterdir()
        if p.is_file() and p.name not in EXCLUDED_FILES
    )


def _extract_numeric_values(text: str) -> set[float]:
    values: set[float] = set()
    for match in re.findall(r"(?<![A-Za-z0-9_])[+-]?\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z0-9_])", text):
        try:
            values.add(float(match.replace(",", "")))
        except ValueError:
            continue
    return values


def _token_matches(token: str, normalized_text: str, numeric_values: set[float]) -> bool:
    tok_clean = token.strip().lower()
    if tok_clean in normalized_text:
        return True

    if _NUM_ONLY_RE.match(tok_clean):
        target = float(tok_clean)
        return any(abs(val - target) <= 1e-6 for val in numeric_values)

    return False


def _get_with_retry(client: httpx.Client, url: str, retries: int = 3) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            resp = client.get(url)
            resp.raise_for_status()
            return resp
        except (httpx.ReadTimeout, httpx.ConnectError) as exc:
            last_exc = exc
            if attempt == retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _poll_document(client: httpx.Client, doc_id: str, timeout_s: float = POLL_TIMEOUT_S) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = _get_with_retry(client, f"/api/documents/{doc_id}")
        last = resp.json()
        if last.get("status") in {"completed", "failed"}:
            return last
        time.sleep(1.5)
    raise AssertionError(f"Timed out waiting for document {doc_id}; last={last}")


@pytest.mark.parametrize("path", _sample_files(), ids=lambda p: p.name)
def test_parser_ocr_extracts_expected_tokens(path: Path) -> None:
    if path.name == "corrupted_invoice.pdf":
        try:
            text, pages = parse_document(path)
        except Exception:
            return
        assert pages >= 1
        assert "corrupted" in text.lower() or "scanned pdf" in text.lower() or len(text.strip()) == 0
        return

    text, pages = parse_document(path)
    assert pages >= 1
    assert text and text.strip(), f"Empty parser output for {path.name}"

    expected_tokens = OCR_EXPECTATIONS.get(path.name, [])
    normalized = " ".join(text.lower().split())
    numeric_values = _extract_numeric_values(normalized)
    missing = [
        tok for tok in expected_tokens
        if not _token_matches(tok, normalized, numeric_values)
    ]
    assert not missing, f"{path.name} missing OCR/parsed tokens {missing}\nTEXT:\n{text}"


def test_upload_all_sample_docs_and_verify_against_truth() -> None:
    truth = _load_truth()
    files = _sample_files()
    assert files, f"No sample files found in {SAMPLE_DIR}"

    timeout = httpx.Timeout(connect=10.0, read=300.0, write=120.0, pool=30.0)
    with httpx.Client(base_url=BASE_URL, timeout=timeout) as client:
        try:
            health = client.get("/health")
            if health.status_code >= 500:
                pytest.skip(f"Backend not healthy at {BASE_URL}: {health.status_code}")
        except httpx.HTTPError as exc:
            pytest.skip(f"Backend unreachable at {BASE_URL}: {exc}")

        multipart = [
            ("files", (p.name, p.read_bytes(), "application/octet-stream"))
            for p in files
        ]
        upload_resp = client.post("/api/documents/upload", files=multipart)
        upload_resp.raise_for_status()
        payload = upload_resp.json()
        uploaded = payload.get("uploaded") or payload.get("documents") or []
        assert len(uploaded) == len(files)

        results_by_name: dict[str, dict[str, Any]] = {}
        for item in uploaded:
            doc_id = item["id"]
            filename = item["filename"]
            doc = _poll_document(client, doc_id)
            results_by_name[filename] = doc

        for filename, expected in truth.items():
            assert filename in results_by_name, f"Missing result for {filename}"
            doc = results_by_name[filename]

            if "expected_status" in expected:
                assert doc.get("status") == expected["expected_status"], (
                    f"{filename}: expected status={expected['expected_status']}, got={doc.get('status')} "
                    f"(err={doc.get('error_message')})"
                )

            if "expected_needs_review" in expected:
                assert bool(doc.get("needs_review")) is bool(expected["expected_needs_review"]), (
                    f"{filename}: expected needs_review={expected['expected_needs_review']}, got={doc.get('needs_review')}"
                )

            if "expected_review_rule" in expected:
                rules = {e.get("rule_code") for e in (doc.get("validation_errors") or [])}
                assert expected["expected_review_rule"] in rules, (
                    f"{filename}: expected rule {expected['expected_review_rule']} in {rules}"
                )

            extracted = doc.get("extracted")
            if not isinstance(extracted, dict):
                try:
                    extracted = json.loads(doc.get("extracted_json") or "{}")
                except ValueError:
                    extracted = {}

            for field in ("invoice_number", "currency"):
                if field in expected and expected[field] is not None:
                    assert extracted.get(field) == expected[field], (
                        f"{filename}: {field} expected={expected[field]!r}, got={extracted.get(field)!r}"
                    )

            if "total" in expected and expected["total"] is not None:
                assert float(extracted.get("total")) == pytest.approx(float(expected["total"]), abs=0.01)
