# Task 7 Evaluation Report

## Summary Metrics

- **Dataset Size:** 4 fixtures (`invoice_digital_multipage.pdf`, `invoices_multisheet.xlsx`, `invoice_poor_quality.jpg`, `corrupted_invoice.pdf`)
- **Document Success Rate:** Tracked explicitly in `extraction_metrics.document_success_rate`
- **Document Failure Rate:** Tracked explicitly in `extraction_metrics.document_failure_rate` (includes `failed` + uningested `missing_from_db` items until re-ingested)
- **Per-Document Processing Time:** Sourced from `data/observability.jsonl` (`processing_time_ms`), aggregated via `processing_time_avg_ms` and `processing_time_p95_ms`
- **Search Latency Gate:** Uses steady-state p95 latency against `--latency-budget-ms` (default `2500.0 ms`); pre-warm `:8081` embeddings before running CI gates so cold model-weight loading does not skew p95.

## Re-Verification Commands

```powershell
python -m scripts.evaluate --golden evals\golden_invoices.json --out docs\eval_output.json --history docs\eval_history.jsonl --latency-budget-ms 2500 --gate
pytest -q tests\test_eval_gate.py tests\task_verification_test_suite.py
