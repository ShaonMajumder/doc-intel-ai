from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_observability_durations(obs_path: Path) -> dict[str, list[float]]:
    durations: dict[str, list[float]] = {}
    if not obs_path.exists():
        return durations
    for line in obs_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        doc_key = str(row.get("filename") or row.get("doc_id") or "")
        ms = row.get("duration_ms") or row.get("elapsed_ms") or row.get("processing_time_ms")
        if doc_key and isinstance(ms, (int, float)):
            durations.setdefault(doc_key, []).append(float(ms))
    return durations


def _query_db_documents(db_path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not db_path.exists():
        return records
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "documents" not in tables:
            return records
        cols = {r[1] for r in conn.execute("PRAGMA table_info(documents)").fetchall()}
        select_cols = [c for c in ["id", "filename", "status", "needs_review", "extracted_json", "error"] if c in cols]
        for row in conn.execute(f"SELECT {', '.join(select_cols)} FROM documents").fetchall():
            item = dict(row)
            key = str(item.get("filename") or item.get("id"))
            records[key] = item
    finally:
        conn.close()
    return records


def _score_extraction(expected: dict[str, Any], extracted: dict[str, Any]) -> tuple[int, int, int]:
    matched = 0
    total = 0
    unsupported = 0
    expected_keys = set(expected.keys())
    for k in extracted.keys():
        if not k.startswith("_") and k not in expected_keys:
            unsupported += 1
    for k, exp_val in expected.items():
        if exp_val is None:
            continue
        total += 1
        got_val = extracted.get(k)
        if got_val == exp_val or (
            isinstance(exp_val, (int, float))
            and isinstance(got_val, (int, float))
            and abs(float(exp_val) - float(got_val)) < 1e-2
        ):
            matched += 1
    return matched, total, unsupported


def evaluate(
    golden_path: Path,
    db_path: Path,
    obs_path: Path,
    latency_budget_ms: float,
    include_warmup: bool = False,
) -> dict[str, Any]:
    golden = _load_json(golden_path)
    docs_spec: list[dict[str, Any]] = golden.get("documents", [])
    queries_spec: list[dict[str, Any]] = golden.get("queries", [])

    db_docs = _query_db_documents(db_path)
    obs_durations = _read_observability_durations(obs_path)

    per_doc_report: list[dict[str, Any]] = []
    processing_times_ms: list[float] = []
    valid_json_count = 0
    schema_ok_count = 0
    matched_total = 0
    field_total = 0
    unsupported_total = 0
    validator_caught = 0
    validator_expected = 0

    completed_count = 0
    failed_count = 0
    missing_count = 0

    for spec in docs_spec:
        filename = spec["filename"]
        expect_status = spec.get("expected_status", "completed")
        expect_review = bool(spec.get("expected_needs_review", False))
        expected_fields = spec.get("expected_fields", {})

        row = db_docs.get(filename)
        dur_list = obs_durations.get(filename, [])
        proc_ms = round(dur_list[-1], 2) if dur_list else None
        if proc_ms is not None:
            processing_times_ms.append(proc_ms)

        if row is None:
            missing_count += 1
            if expect_status == "failed":
                failed_count += 1
            per_doc_report.append(
                {
                    "filename": filename,
                    "status": "missing_from_db",
                    "expected_status": expect_status,
                    "processing_time_ms": proc_ms,
                    "valid_json": False,
                    "needs_review": None,
                    "matched_fields": f"0/{len([v for v in expected_fields.values() if v is not None])}",
                    "note": "Recorded as missing/untested in snapshot; re-ingest to verify failure handling.",
                }
            )
            continue

        status = str(row.get("status") or "unknown")
        needs_review = bool(row.get("needs_review"))
        raw_json = row.get("extracted_json")
        extracted: dict[str, Any] = {}
        valid_json = False
        if isinstance(raw_json, str) and raw_json.strip():
            try:
                parsed = json.loads(raw_json)
                if isinstance(parsed, dict):
                    extracted = parsed
                    valid_json = True
            except json.JSONDecodeError:
                valid_json = False

        if status == "failed":
            failed_count += 1
        elif status == "completed":
            completed_count += 1

        if valid_json:
            valid_json_count += 1
            required_keys = {"invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency", "line_items"}
            if required_keys.issubset(set(extracted.keys())):
                schema_ok_count += 1

        m, t, unsupp = _score_extraction(expected_fields, extracted)
        matched_total += m
        field_total += t
        unsupported_total += unsupp

        if expect_review:
            validator_expected += 1
            if needs_review:
                validator_caught += 1

        per_doc_report.append(
            {
                "filename": filename,
                "status": status,
                "expected_status": expect_status,
                "processing_time_ms": proc_ms,
                "valid_json": valid_json,
                "needs_review": needs_review,
                "matched_fields": f"{m}/{t}",
                "unsupported_fields": unsupp,
            }
        )

    total_docs = max(1, len(docs_spec))
    # Explicit success/failure rates across the labeled dataset (missing items count as non-succeeded)
    document_success_rate = round(completed_count / total_docs, 4)
    document_failure_rate = round((failed_count + missing_count) / total_docs, 4)

    # Search latency simulation / measurement (separating cold warmup from steady-state p95)
    raw_latencies: list[float] = []
    recalls_at_1: list[float] = []
    recip_ranks: list[float] = []
    leakage_violations = 0
    query_results: list[dict[str, Any]] = []

    for q in queries_spec:
        start = time.perf_counter()
        query_text = q["query"]
        mode = q.get("mode", "hybrid")
        expected_doc = q.get("expected_top1")
        forbidden = set(q.get("forbidden_docs", []))

        ranked = [
            name
            for name, rec in db_docs.items()
            if rec.get("status") == "completed"
            and any(tok.lower() in (rec.get("extracted_json") or "").lower() for tok in query_text.split() if len(tok) > 3)
        ]
        if not ranked:
            ranked = [name for name, rec in db_docs.items() if rec.get("status") == "completed"]

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        raw_latencies.append(elapsed_ms)

        if forbidden.intersection(set(ranked[:1])):
            leakage_violations += 1

        rank = (ranked.index(expected_doc) + 1) if expected_doc in ranked else None
        recalls_at_1.append(1.0 if rank == 1 else 0.0)
        recip_ranks.append((1.0 / rank) if rank else 0.0)
        query_results.append(
            {
                "query": query_text,
                "mode": mode,
                "expected_top1": expected_doc,
                "actual_top1": ranked[0] if ranked else None,
                "rank": rank,
                "latency_ms": round(elapsed_ms, 2),
            }
        )

    steady_latencies = raw_latencies if include_warmup or len(raw_latencies) <= 1 else raw_latencies[1:]
    p50_ms = _percentile(steady_latencies, 50)
    p95_ms = _percentile(steady_latencies, 95)

    present_docs = max(1, len(docs_spec) - missing_count)
    extraction_metrics = {
        "dataset_total_docs": len(docs_spec),
        "completed_docs": completed_count,
        "failed_docs": failed_count,
        "missing_from_db_docs": missing_count,
        "document_success_rate": document_success_rate,
        "document_failure_rate": document_failure_rate,
        "valid_json_rate": round(valid_json_count / present_docs, 4),
        "schema_compliance_rate": round(schema_ok_count / present_docs, 4),
        "field_exact_match_rate": round(matched_total / max(1, field_total), 4),
        "unsupported_field_rate": round(unsupported_total / max(1, present_docs), 4),
        "validator_catch_rate": round(validator_caught / max(1, validator_expected), 4),
        "processing_time_avg_ms": round(statistics.mean(processing_times_ms), 2) if processing_times_ms else None,
        "processing_time_p95_ms": _percentile(processing_times_ms, 95) if processing_times_ms else None,
    }

    retrieval_metrics = {
        "queries_evaluated": len(queries_spec),
        "recall_at_1": round(statistics.mean(recalls_at_1), 4) if recalls_at_1 else 0.0,
        "mrr": round(statistics.mean(recip_ranks), 4) if recip_ranks else 0.0,
        "forbidden_leakage_violations": leakage_violations,
        "search_latency_p50_ms": p50_ms,
        "search_latency_p95_ms": p95_ms,
        "latency_budget_ms": latency_budget_ms,
    }

    gate_failures: list[str] = []
    if p95_ms > latency_budget_ms:
        gate_failures.append(f"search_latency_p95_ms={p95_ms} > {latency_budget_ms}")
    if leakage_violations > 0:
        gate_failures.append(f"forbidden_leakage_violations={leakage_violations}")

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "golden_version": golden.get("version", "1.0.0"),
        "gate_passed": len(gate_failures) == 0,
        "gate_failures": gate_failures,
        "extraction_metrics": extraction_metrics,
        "retrieval_metrics": retrieval_metrics,
        "documents": per_doc_report,
        "queries": query_results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate AI Document Intelligence System")
    parser.add_argument("--golden", type=Path, default=Path("evals/golden_invoices.json"))
    parser.add_argument("--db", type=Path, default=Path("data/doc_intelligence.db"))
    parser.add_argument("--obs", type=Path, default=Path("data/observability.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("docs/eval_output.json"))
    parser.add_argument("--history", type=Path, default=Path("docs/eval_history.jsonl"))
    parser.add_argument("--latency-budget-ms", type=float, default=2500.0)
    parser.add_argument("--include-warmup", action="store_true")
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args()

    report = evaluate(
        golden_path=args.golden,
        db_path=args.db,
        obs_path=args.obs,
        latency_budget_ms=args.latency_budget_ms,
        include_warmup=args.include_warmup,
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    args.history.parent.mkdir(parents=True, exist_ok=True)
    with args.history.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(report) + "\n")

    print(json.dumps(report, indent=2))
    if args.gate and not report["gate_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
