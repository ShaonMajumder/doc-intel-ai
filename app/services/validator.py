from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import asdict, dataclass
from typing import Any

from app.db import get_conn


@dataclass
class ValidationIssue:
    rule_code: str
    severity: str  # "error" | "warning"
    field: str
    message: str


def _to_finite_float(value: Any) -> tuple[bool, float | None]:
    """Return (is_valid_number_or_none, parsed_float)."""
    if value is None or isinstance(value, bool):
        return True, None
    if isinstance(value, (int, float)):
        num = float(value)
        return (math.isfinite(num), num if math.isfinite(num) else None)
    text = str(value).strip().replace(",", "")
    if not text:
        return True, None
    try:
        num = float(text)
    except ValueError:
        return False, None
    return (math.isfinite(num), num if math.isfinite(num) else None)


def _find_duplicate_invoices(
    conn: sqlite3.Connection,
    *,
    doc_id: str | None,
    file_hash: str | None,
    invoice_number: str | None,
    supplier_name: str | None,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    if file_hash:
        row = conn.execute(
            "SELECT id, filename FROM documents WHERE file_hash = ? AND (? IS NULL OR id != ?) LIMIT 1",
            (file_hash, doc_id, doc_id),
        ).fetchone()
        if row:
            issues.append(
                ValidationIssue(
                    rule_code="DUPLICATE_FILE",
                    severity="warning",
                    field="file_hash",
                    message=f"Duplicate file content matches document {row['id']} ({row['filename']}).",
                )
            )

    if invoice_number:
        norm_inv = invoice_number.strip().upper()
        rows = conn.execute(
            "SELECT id, extracted_json FROM documents WHERE id != ? OR ? IS NULL",
            (doc_id or "", doc_id),
        ).fetchall()
        for r in rows:
            raw_json = r["extracted_json"]
            if not raw_json:
                continue
            try:
                prev = json.loads(raw_json)
            except (TypeError, ValueError):
                continue
            if not isinstance(prev, dict):
                continue
            prev_inv = str(prev.get("invoice_number") or "").strip().upper()
            if prev_inv != norm_inv:
                continue
            prev_sup = str(prev.get("supplier_name") or "").strip().lower()
            curr_sup = (supplier_name or "").strip().lower()
            if curr_sup and prev_sup and curr_sup != prev_sup:
                continue
            issues.append(
                ValidationIssue(
                    rule_code="DUPLICATE_INVOICE",
                    severity="warning",
                    field="invoice_number",
                    message=f"Duplicate invoice {invoice_number} also found in document {r['id']}.",
                )
            )
            break

    return issues


def validate_invoice(
    extracted: dict[str, Any] | None,
    *,
    doc_id: str | None = None,
    file_hash: str | None = None,
    db_conn: sqlite3.Connection | None = None,
    tolerance: float = 0.02,
) -> dict[str, Any]:
    data = extracted if isinstance(extracted, dict) else {}
    issues: list[ValidationIssue] = []

    # 1. Missing required / core fields
    for field in ("invoice_number", "total"):
        val = data.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            issues.append(
                ValidationIssue(
                    rule_code="MISSING_FIELD",
                    severity="error",
                    field=field,
                    message=f"Missing required field: {field}.",
                )
            )

    for field in ("invoice_date", "supplier_name", "customer_name", "currency"):
        val = data.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            issues.append(
                ValidationIssue(
                    rule_code="MISSING_FIELD",
                    severity="warning",
                    field=field,
                    message=f"Missing optional/recommended field: {field}.",
                )
            )

    # 2. Numeric sanity checks on header amounts
    amounts: dict[str, float | None] = {}
    for field in ("subtotal", "tax", "total"):
        ok, num = _to_finite_float(data.get(field))
        if not ok:
            issues.append(
                ValidationIssue(
                    rule_code="INVALID_NUMERIC",
                    severity="error",
                    field=field,
                    message=f"Non-numeric or non-finite value for {field}: {data.get(field)!r}.",
                )
            )
            amounts[field] = None
            continue
        if num is not None and num < 0:
            issues.append(
                ValidationIssue(
                    rule_code="NEGATIVE_AMOUNT",
                    severity="error",
                    field=field,
                    message=f"Negative amount for {field}: {num}.",
                )
            )
        amounts[field] = num

    subtotal = amounts["subtotal"]
    tax = amounts["tax"]
    total = amounts["total"]

    # 3. Subtotal + tax vs. total consistency
    if subtotal is not None and total is not None:
        effective_tax = tax if tax is not None else 0.0
        expected_total = round(subtotal + effective_tax, 2)
        if abs(expected_total - total) > tolerance:
            issues.append(
                ValidationIssue(
                    rule_code="TOTAL_MISMATCH",
                    severity="error",
                    field="total",
                    message=(
                        f"subtotal ({subtotal}) + tax ({effective_tax}) = {expected_total} "
                        f"!= total ({total})."
                    ),
                )
            )

    # 4. Line items validation & subtotal reconciliation
    line_items = data.get("line_items")
    line_sum = 0.0
    counted_items = 0

    if not isinstance(line_items, list) or len(line_items) == 0:
        issues.append(
            ValidationIssue(
                rule_code="MISSING_LINE_ITEMS",
                severity="warning",
                field="line_items",
                message="No line items extracted.",
            )
        )
    else:
        for idx, item in enumerate(line_items, start=1):
            if not isinstance(item, dict):
                issues.append(
                    ValidationIssue(
                        rule_code="INVALID_LINE_ITEM",
                        severity="warning",
                        field=f"line_items[{idx}]",
                        message="Line item is not a structured object.",
                    )
                )
                continue

            ok_qty, qty = _to_finite_float(item.get("quantity"))
            ok_unit, unit = _to_finite_float(item.get("unit_price"))
            ok_amt, amt = _to_finite_float(item.get("amount"))

            if not ok_qty or (qty is not None and qty <= 0):
                issues.append(
                    ValidationIssue(
                        rule_code="INVALID_NUMERIC",
                        severity="warning",
                        field=f"line_items[{idx}].quantity",
                        message=f"Invalid or non-positive quantity: {item.get('quantity')!r}.",
                    )
                )
            if not ok_unit or (unit is not None and unit < 0):
                issues.append(
                    ValidationIssue(
                        rule_code="INVALID_NUMERIC",
                        severity="warning",
                        field=f"line_items[{idx}].unit_price",
                        message=f"Invalid or negative unit_price: {item.get('unit_price')!r}.",
                    )
                )
            if not ok_amt or (amt is not None and amt < 0):
                issues.append(
                    ValidationIssue(
                        rule_code="INVALID_NUMERIC",
                        severity="error",
                        field=f"line_items[{idx}].amount",
                        message=f"Invalid or negative amount: {item.get('amount')!r}.",
                    )
                )

            if ok_qty and ok_unit and ok_amt and qty is not None and unit is not None and amt is not None:
                if abs((qty * unit) - amt) > tolerance:
                    issues.append(
                        ValidationIssue(
                            rule_code="LINE_AMOUNT_MISMATCH",
                            severity="warning",
                            field=f"line_items[{idx}].amount",
                            message=f"qty ({qty}) * unit_price ({unit}) != amount ({amt}).",
                        )
                    )

            if ok_amt and amt is not None:
                line_sum += amt
                counted_items += 1

        if subtotal is not None and counted_items > 0 and abs(line_sum - subtotal) > tolerance:
            issues.append(
                ValidationIssue(
                    rule_code="SUBTOTAL_LINE_MISMATCH",
                    severity="error",
                    field="subtotal",
                    message=f"Sum of line items ({round(line_sum, 2)}) != subtotal ({subtotal}).",
                )
            )

    # 5. Duplicate invoice / file checks
    invoice_number = data.get("invoice_number") if isinstance(data.get("invoice_number"), str) else None
    supplier_name = data.get("supplier_name") if isinstance(data.get("supplier_name"), str) else None

    own_conn = False
    conn = db_conn
    if conn is None:
        try:
            conn = get_conn()
            own_conn = True
        except Exception:
            conn = None

    if conn is not None:
        try:
            issues.extend(
                _find_duplicate_invoices(
                    conn,
                    doc_id=doc_id,
                    file_hash=file_hash,
                    invoice_number=invoice_number,
                    supplier_name=supplier_name,
                )
            )
        finally:
            if own_conn:
                conn.close()

    errors = [asdict(i) for i in issues if i.severity == "error"]
    warnings = [asdict(i) for i in issues if i.severity == "warning"]
    needs_review = len(issues) > 0

    return {
        "valid": len(errors) == 0,
        "needs_review": needs_review,
        "errors": errors,
        "warnings": warnings,
        "issues": [asdict(i) for i in issues],
    }


def validate_extraction(
    conn: sqlite3.Connection | None,
    doc_id: str,
    extracted: dict[str, Any] | None,
    file_hash: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Backwards-compatible entry point expected by app.main / legacy callers."""
    if file_hash is None and conn is not None:
        try:
            row = conn.execute("SELECT file_hash FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if row:
                file_hash = row["file_hash"]
        except Exception:
            file_hash = None

    result = validate_invoice(
        extracted,
        doc_id=doc_id,
        file_hash=file_hash,
        db_conn=conn,
    )
    issues = result.get("issues") or []
    return issues, bool(result.get("needs_review"))
