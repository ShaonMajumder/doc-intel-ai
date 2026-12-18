# Architecture & Design Decisions
- FastAPI backend with background task queue for multi-format document ingestion (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV).
- Local LLM routing to `Qwen3-4B-Thinking` (:8080) and `Qwen2.5-Coder-1.5B` (:8081) with `<think>` stripping and deterministic heuristic fallback.
- SQLite + FTS5 keyword search + cosine token similarity semantic/hybrid search.
