from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import error, request

_THINK_BLOCK_RE = re.compile(r"<think\b[^>]*>.*?</think>", re.DOTALL | re.IGNORECASE)
_OPEN_THINK_RE = re.compile(r"<think\b[^>]*>.*$", re.DOTALL | re.IGNORECASE)
_FENCE_START_RE = re.compile(r"^\s*```(?:json)?\s*", re.IGNORECASE)
_FENCE_END_RE = re.compile(r"\s*```\s*$")
_PAGE_MARKER_RE = re.compile(r"---\s*PAGE\s+\d+\s*---", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(
    r"^\s*\[(?:Scanned PDF|OCR unavailable or blank).*\]\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _candidate_urls() -> list[str]:
    primary = os.getenv("LLM_PRIMARY_URL", "http://127.0.0.1:8080/v1").rstrip("/")
    coder = os.getenv("LLM_CODER_URL", primary).rstrip("/")
    urls: list[str] = []
    for u in (primary, coder):
        if u and u not in urls:
            urls.append(u)
    return urls


def _has_usable_ocr_text(raw_text: str) -> bool:
    """Block LLM calls on empty or placeholder-only OCR output to prevent hallucinations."""
    if not raw_text:
        return False
    cleaned = _PAGE_MARKER_RE.sub("", raw_text).strip()
    if not cleaned or _PLACEHOLDER_RE.match(cleaned):
        return False
    alnum_count = sum(ch.isalnum() for ch in cleaned)
    return alnum_count >= 10


def _empty_result(extractor_name: str, reason: str) -> dict[str, Any]:
    return {
        "invoice_number": None,
        "invoice_date": None,
        "supplier_name": None,
        "customer_name": None,
        "subtotal": None,
        "tax": None,
        "total": None,
        "currency": None,
        "line_items": [],
        "_extractor": extractor_name,
        "_llm_debug": {
            "fallback_enabled": False,
            "skipped_reason": reason,
            "attempts": [],
        },
    }


def strip_reasoning_and_fences(raw: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", raw)
    cleaned = _OPEN_THINK_RE.sub("", cleaned).strip()
    cleaned = _FENCE_START_RE.sub("", cleaned)
    cleaned = _FENCE_END_RE.sub("", cleaned).strip()
    return cleaned


def parse_llm_json(raw: str) -> dict[str, Any] | None:
    cleaned = strip_reasoning_and_fences(raw)
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    data = json.loads(cleaned[start : i + 1])
                    return data if isinstance(data, dict) else None
                except json.JSONDecodeError:
                    return None
    return None


def _append_debug_log(entry: dict[str, Any]) -> None:
    enabled = os.getenv("LLM_DEBUG_LOG", "true").lower() in {"1", "true", "yes"}
    if not enabled:
        return
    log_path = Path(os.getenv("LLM_DEBUG_LOG_PATH", "data/llm_debug.jsonl"))
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": datetime.now(timezone.utc).isoformat(), **entry}
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _flatten_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    return str(content)


def _read_sse_stream(resp: Any, diag: dict[str, Any]) -> str:
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    raw_lines: list[str] = []

    while True:
        line_bytes = resp.readline()
        if not line_bytes:
            break
        line = line_bytes.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if len(raw_lines) < 40:
            raw_lines.append(line[:200])
        if not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if data_str == "[DONE]":
            break
        try:
            chunk = json.loads(data_str)
        except json.JSONDecodeError:
            continue
        choices = chunk.get("choices") or []
        if not choices:
            continue
        choice = choices[0]
        delta = choice.get("delta") or {}
        delta_content = _flatten_content(delta.get("content"))
        if delta_content:
            content_parts.append(delta_content)
        delta_reasoning = _flatten_content(delta.get("reasoning_content"))
        if delta_reasoning:
            reasoning_parts.append(delta_reasoning)
        if not delta_content and choice.get("text"):
            content_parts.append(str(choice["text"]))

    if reasoning_parts:
        diag["reasoning_preview"] = "".join(reasoning_parts)[-1000:]
    diag["raw_body_preview"] = "\n".join(raw_lines)[:1500]
    return "".join(content_parts).strip()


def _send_chat_request(
    endpoint: str,
    payload: dict[str, Any],
    timeout_s: float,
    stream: bool,
    diag: dict[str, Any],
) -> tuple[str | None, int | None]:
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=timeout_s) as resp:
            status = getattr(resp, "status", 200)
            diag["http_status"] = status
            if stream:
                content_str = _read_sse_stream(resp, diag)
                return (content_str or None), status

            raw = resp.read().decode("utf-8", errors="replace")
            diag["raw_body_preview"] = raw[:1500]
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                diag["error"] = f"Envelope JSONDecodeError: {exc}"
                return None, status

            choices = data.get("choices") or []
            if not choices:
                diag["error"] = "No choices in LLM response"
                return None, status

            msg = choices[0].get("message") or {}
            reasoning = _flatten_content(msg.get("reasoning_content"))
            if reasoning:
                diag["reasoning_preview"] = reasoning[-1000:]
            content = _flatten_content(msg.get("content")) or str(choices[0].get("text") or "")
            return (content.strip() or None), status

    except error.HTTPError as exc:
        status = exc.code
        diag["http_status"] = status
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        diag["error"] = f"HTTPError {exc.code}: {exc.reason}"
        diag["raw_body_preview"] = err_body[:1500]
        return None, status
    except (error.URLError, TimeoutError, OSError) as exc:
        diag["error"] = f"{type(exc).__name__}: {exc}"
        return None, None


def _call_chat_completions(
    base_url: str,
    prompt: str,
    timeout_s: float = 240.0,
) -> tuple[str | None, dict[str, Any]]:
    model_name = os.getenv("LLM_MODEL", "qwen3.5-2b")
    endpoint = f"{base_url}/chat/completions"
    stream_enabled = os.getenv("LLM_STREAM", "true").lower() in {"1", "true", "yes"}
    disable_thinking = os.getenv("LLM_DISABLE_THINKING", "true").lower() in {"1", "true", "yes"}
    max_tokens = int(os.getenv("LLM_MAX_TOKENS", "512"))

    payload: dict[str, Any] = {
        "model": model_name,
        "temperature": float(os.getenv("LLM_TEMPERATURE", "0.0")),
        "max_tokens": max_tokens,
        "stream": stream_enabled,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Return ONLY valid JSON with keys: invoice_number, invoice_date, supplier_name, "
                    "customer_name, subtotal, tax, total, currency, line_items. "
                    "Extract strictly from the provided text. Use null for missing or uncertain values. "
                    "NEVER invent or guess example values."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }
    if disable_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}

    start_t = time.perf_counter()
    diag: dict[str, Any] = {
        "endpoint": endpoint,
        "model": model_name,
        "stream": stream_enabled,
        "max_tokens": max_tokens,
        "http_status": None,
        "elapsed_ms": 0,
        "error": None,
        "reasoning_preview": None,
        "raw_body_preview": None,
        "extracted_content_preview": None,
        "parsed_json": False,
    }

    content_str, status = _send_chat_request(endpoint, payload, timeout_s, stream_enabled, diag)

    # Retry once without chat_template_kwargs if server rejects unknown field with 400
    if content_str is None and status == 400 and "chat_template_kwargs" in payload:
        retry_payload = dict(payload)
        retry_payload.pop("chat_template_kwargs", None)
        diag["retry_without_thinking_kwarg"] = True
        content_str, status = _send_chat_request(endpoint, retry_payload, timeout_s, stream_enabled, diag)

    # Fallback to non-streaming if SSE stream returned empty
    if content_str is None and stream_enabled and status == 200:
        retry_payload = dict(payload)
        retry_payload["stream"] = False
        diag["retry_non_stream"] = True
        content_str, status = _send_chat_request(endpoint, retry_payload, timeout_s, False, diag)

    diag["elapsed_ms"] = round((time.perf_counter() - start_t) * 1000, 1)
    if content_str:
        diag["extracted_content_preview"] = content_str[:2000]
        diag["error"] = None
    elif not diag["error"]:
        diag["error"] = "Empty content in LLM response"

    return content_str, diag


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).replace(",", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _heuristic_extract(text: str) -> dict[str, Any]:
    inv_match = re.search(
        r"(?:INVOICE\s*#?|Invoice\s*No\.?:?|RECEIPT\s*#?|Receipt\s*No\.?:?)\s*([A-Z0-9_-]+)",
        text,
        re.IGNORECASE,
    )
    date_match = re.search(
        r"(?:Date|Invoice\s*Date)\s*:?\s*(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})",
        text,
        re.IGNORECASE,
    )
    supplier_match = re.search(r"Supplier\s*[:.]\s*(.+)", text, re.IGNORECASE)
    customer_match = re.search(r"Customer\s*[:.]\s*(.+)", text, re.IGNORECASE)

    subtotal_match = re.search(r"Subtotal\s*:?\s*([0-9][0-9,]*(?:\.\d+)?)", text, re.IGNORECASE)
    tax_match = re.search(r"\bTax\s*:?\s*([0-9][0-9,]*(?:\.\d+)?)", text, re.IGNORECASE)
    total_match = re.search(r"\bTotal\s*:?\s*([0-9][0-9,]*(?:\.\d+)?)", text, re.IGNORECASE)
    currency_match = re.search(r"\b(USD|EUR|GBP|BDT|INR|CAD|AUD)\b", text)

    line_items: list[dict[str, Any]] = []
    for line in text.splitlines():
        m = re.match(
            r"^\s*\d+\.\s*(.+?)\s*-\s*Qty\s*(\d+(?:\.\d+)?)\s*-\s*Amount\s*([0-9][0-9,]*(?:\.\d+)?)\s*$",
            line.strip(),
            re.IGNORECASE,
        )
        if m:
            qty = float(m.group(2))
            amt = float(m.group(3).replace(",", ""))
            line_items.append(
                {
                    "description": m.group(1).strip(),
                    "quantity": qty,
                    "unit_price": round(amt / qty, 2) if qty else None,
                    "amount": amt,
                }
            )

    def clean_party(match: re.Match[str] | None) -> str | None:
        if not match:
            return None
        val = match.group(1).strip()
        val = re.split(r"\s+(?:Customer|Subtotal|Tax|Total)\s*:", val, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        return val or None

    return {
        "invoice_number": inv_match.group(1).strip() if inv_match else None,
        "invoice_date": date_match.group(1).strip() if date_match else None,
        "supplier_name": clean_party(supplier_match),
        "customer_name": clean_party(customer_match),
        "subtotal": _parse_float(subtotal_match.group(1)) if subtotal_match else None,
        "tax": _parse_float(tax_match.group(1)) if tax_match else None,
        "total": _parse_float(total_match.group(1)) if total_match else None,
        "currency": currency_match.group(1) if currency_match else None,
        "line_items": line_items,
        "_extractor": "heuristic_fallback",
    }


def _normalize_schema(data: dict[str, Any], extractor_name: str) -> dict[str, Any]:
    raw_items = data.get("line_items")
    items = raw_items if isinstance(raw_items, list) else []

    def clean_str(key: str) -> str | None:
        val = data.get(key)
        if val is None:
            return None
        s = str(val).strip()
        return s if s else None

    return {
        "invoice_number": clean_str("invoice_number"),
        "invoice_date": clean_str("invoice_date"),
        "supplier_name": clean_str("supplier_name"),
        "customer_name": clean_str("customer_name"),
        "subtotal": _parse_float(data.get("subtotal")),
        "tax": _parse_float(data.get("tax")),
        "total": _parse_float(data.get("total")),
        "currency": clean_str("currency"),
        "line_items": items,
        "_extractor": extractor_name,
    }


def extract_invoice_fields(raw_text: str) -> dict[str, Any]:
    if not _has_usable_ocr_text(raw_text):
        result = _empty_result(
            "guard:empty_ocr",
            "OCR/parsed text was empty or placeholder-only; skipped LLM to prevent hallucination.",
        )
        _append_debug_log({"extractor": result["_extractor"], "reason": "empty_ocr"})
        return result

    fallback_enabled = os.getenv("LLM_FALLBACK_MODE", "false").lower() in {"1", "true", "yes"}
    max_chars = int(os.getenv("LLM_MAX_TEXT_CHARS", "4000"))
    prompt = f"Extract invoice JSON from:\n\n{raw_text[:max_chars]}"
    attempts: list[dict[str, Any]] = []

    if not fallback_enabled:
        timeout_s = float(os.getenv("LLM_TIMEOUT_SECONDS", "240"))
        for base_url in _candidate_urls():
            raw_reply, diag = _call_chat_completions(base_url, prompt, timeout_s=timeout_s)
            if raw_reply:
                parsed = parse_llm_json(raw_reply)
                if parsed is not None:
                    diag["parsed_json"] = True
                    attempts.append(diag)
                    model_tag = os.getenv("LLM_MODEL", "qwen3.5-2b")
                    result = _normalize_schema(parsed, f"llm:{model_tag}")
                    result["_llm_debug"] = {"fallback_enabled": False, "attempts": attempts}
                    _append_debug_log({"extractor": result["_extractor"], "attempts": attempts})
                    return result
                diag["error"] = diag["error"] or "Failed to parse JSON from LLM content"
            attempts.append(diag)

    result = _heuristic_extract(raw_text)
    result["_llm_debug"] = {"fallback_enabled": fallback_enabled, "attempts": attempts}
    _append_debug_log({"extractor": result["_extractor"], "attempts": attempts})
    return result
