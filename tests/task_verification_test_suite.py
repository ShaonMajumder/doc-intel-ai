from __future__ import annotations

import json
from pathlib import Path
import pytest


SAMPLE_DOCS = Path("sample_docs")


@pytest.mark.parametrize(
    "filename",
    [
        "invoice_digital_multipage.pdf",
        "invoices_multisheet.xlsx",
        "invoice_poor_quality.jpg",
        "corrupted_invoice.pdf",
    ],
)
def test_sample_fixtures_exist_and_non_empty(filename: str) -> None:
    path = SAMPLE_DOCS / filename
    assert path.exists(), f"Missing fixture: {path}"
    assert path.stat().st_size > 0, f"Empty fixture: {path}"


def test_golden_dataset_includes_corrupted_fixture() -> None:
    golden_path = Path("evals/golden_invoices.json")
    assert golden_path.exists()
    data = json.loads(golden_path.read_text(encoding="utf-8"))
    filenames = {d["filename"] for d in data.get("documents", [])}
    assert "corrupted_invoice.pdf" in filenames
