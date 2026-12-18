from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log_path() -> Path:
    root = Path(__file__).resolve().parent.parent.parent
    raw = os.getenv("OBS_LOG_PATH", "data/observability.jsonl")
    p = Path(raw)
    return p if p.is_absolute() else (root / p)


class ObservabilityStore:
    def __init__(self, max_events: int = 500) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._started_iso = _utc_now()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)

        self.http_total = 0
        self.http_errors = 0
        self.http_latency_ms_sum = 0.0
        self.http_by_status: Counter[str] = Counter()

        self.llm_calls = 0
        self.llm_errors = 0
        self.llm_latency_ms_sum = 0.0

        self.embed_calls = 0
        self.embed_errors = 0
        self.embed_latency_ms_sum = 0.0
        self.embed_by_backend: Counter[str] = Counter()

    def _append_jsonl(self, record: dict[str, Any]) -> None:
        if os.getenv("OBS_LOG_ENABLED", "true").lower() not in {"1", "true", "yes"}:
            return
        try:
            path = _log_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def record_http(self, method: str, path: str, status_code: int, latency_ms: float) -> None:
        ev = {
            "ts": _utc_now(),
            "kind": "http",
            "method": method,
            "path": path,
            "status_code": status_code,
            "latency_ms": round(latency_ms, 2),
        }
        with self._lock:
            self.http_total += 1
            if status_code >= 400:
                self.http_errors += 1
            self.http_latency_ms_sum += latency_ms
            self.http_by_status[str(status_code)] += 1
            self._events.append(ev)
        self._append_jsonl(ev)

    def record_llm(
        self,
        model: str,
        ok: bool,
        latency_ms: float,
        status_code: int | None = None,
        error: str | None = None,
    ) -> None:
        ev = {
            "ts": _utc_now(),
            "kind": "llm",
            "model": model,
            "ok": ok,
            "status_code": status_code,
            "latency_ms": round(latency_ms, 2),
            "error": (error or "")[:300] or None,
        }
        with self._lock:
            self.llm_calls += 1
            if not ok:
                self.llm_errors += 1
            self.llm_latency_ms_sum += latency_ms
            self._events.append(ev)
        self._append_jsonl(ev)

    def record_embedding(
        self,
        backend: str,
        ok: bool,
        latency_ms: float,
        chars: int = 0,
        dims: int = 0,
        error: str | None = None,
    ) -> None:
        ev = {
            "ts": _utc_now(),
            "kind": "embedding",
            "backend": backend,
            "ok": ok,
            "chars": chars,
            "dims": dims,
            "latency_ms": round(latency_ms, 2),
            "error": (error or "")[:300] or None,
        }
        with self._lock:
            self.embed_calls += 1
            if not ok:
                self.embed_errors += 1
            self.embed_latency_ms_sum += latency_ms
            self.embed_by_backend[backend] += 1
            self._events.append(ev)
        self._append_jsonl(ev)

    def snapshot(self, recent_limit: int = 40) -> dict[str, Any]:
        with self._lock:
            http_avg = (self.http_latency_ms_sum / self.http_total) if self.http_total else 0.0
            llm_avg = (self.llm_latency_ms_sum / self.llm_calls) if self.llm_calls else 0.0
            emb_avg = (self.embed_latency_ms_sum / self.embed_calls) if self.embed_calls else 0.0
            return {
                "started_at": self._started_iso,
                "uptime_sec": round(time.monotonic() - self._started_at, 1),
                "web": {
                    "requests_total": self.http_total,
                    "errors_total": self.http_errors,
                    "avg_latency_ms": round(http_avg, 2),
                    "by_status": dict(self.http_by_status),
                },
                "base_llm": {
                    "url": os.getenv("LLM_PRIMARY_URL", "http://127.0.0.1:8080/v1"),
                    "model": os.getenv("LLM_MODEL", "qwen3.5-2b"),
                    "calls_total": self.llm_calls,
                    "errors_total": self.llm_errors,
                    "avg_latency_ms": round(llm_avg, 2),
                },
                "embeddings": {
                    "url": os.getenv("LLM_EMBEDDING_URL", ""),
                    "model": os.getenv("LLM_EMBEDDING_MODEL", ""),
                    "calls_total": self.embed_calls,
                    "errors_total": self.embed_errors,
                    "avg_latency_ms": round(emb_avg, 2),
                    "by_backend": dict(self.embed_by_backend),
                },
                "recent_events": list(self._events)[-recent_limit:],
            }

    def to_prometheus(self, probes: dict[str, Any]) -> str:
        snap = self.snapshot(recent_limit=0)
        lines = [
            "# HELP docintel_uptime_seconds Web server uptime in seconds",
            "# TYPE docintel_uptime_seconds gauge",
            f"docintel_uptime_seconds {snap['uptime_sec']}",
            "# HELP docintel_http_requests_total Total HTTP requests",
            "# TYPE docintel_http_requests_total counter",
            f"docintel_http_requests_total {snap['web']['requests_total']}",
            "# HELP docintel_http_errors_total Total HTTP 4xx/5xx responses",
            "# TYPE docintel_http_errors_total counter",
            f"docintel_http_errors_total {snap['web']['errors_total']}",
            "# HELP docintel_llm_calls_total Base LLM calls",
            "# TYPE docintel_llm_calls_total counter",
            f"docintel_llm_calls_total {snap['base_llm']['calls_total']}",
            "# HELP docintel_llm_errors_total Base LLM errors",
            "# TYPE docintel_llm_errors_total counter",
            f"docintel_llm_errors_total {snap['base_llm']['errors_total']}",
            "# HELP docintel_embed_calls_total Embedding calls",
            "# TYPE docintel_embed_calls_total counter",
            f"docintel_embed_calls_total {snap['embeddings']['calls_total']}",
            "# HELP docintel_embed_errors_total Embedding errors",
            "# TYPE docintel_embed_errors_total counter",
            f"docintel_embed_errors_total {snap['embeddings']['errors_total']}",
        ]
        for name, info in probes.items():
            up = 1 if info.get("up") else 0
            lat = info.get("latency_ms", -1)
            lines.append(f'docintel_dependency_up{{target="{name}"}} {up}')
            lines.append(f'docintel_dependency_latency_ms{{target="{name}"}} {lat}')
        return "\n".join(lines) + "\n"


obs = ObservabilityStore()


def _probe_models_endpoint(base_url: str, timeout_s: float = 2.0) -> dict[str, Any]:
    if not base_url:
        return {"up": False, "url": "", "latency_ms": None, "error": "not configured"}
    url = base_url.rstrip("/")
    if not url.endswith("/models"):
        url = f"{url}/models"
    t0 = time.perf_counter()
    try:
        resp = httpx.get(url, timeout=timeout_s)
        dt = round((time.perf_counter() - t0) * 1000, 2)
        resp.raise_for_status()
        payload = resp.json() if resp.content else {}
        models = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
        return {"up": True, "url": url, "status_code": resp.status_code, "latency_ms": dt, "models": models}
    except Exception as exc:
        dt = round((time.perf_counter() - t0) * 1000, 2)
        return {"up": False, "url": url, "latency_ms": dt, "error": str(exc)[:200]}


def probe_dependencies() -> dict[str, Any]:
    return {
        "base_llm_8080": _probe_models_endpoint(os.getenv("LLM_PRIMARY_URL", "http://127.0.0.1:8080/v1")),
        "embeddings_8081": _probe_models_endpoint(os.getenv("LLM_EMBEDDING_URL", "")),
    }
