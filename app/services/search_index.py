from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import time
from collections import Counter
from typing import Any

import httpx

from app.services.observability import obs

_TOKEN_RE = re.compile(r"[a-z0-9_.-]{2,}|৳", re.IGNORECASE)
_NUM_TOKEN_RE = re.compile(r"^\d+(?:\.\d+)?$")
_CURRENCY_ALIASES = {
    "bdt": "bdt",
    "৳": "bdt",
    "taka": "bdt",
    "tk": "bdt",
}
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "document",
    "documents",
    "find",
    "for",
    "from",
    "has",
    "have",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "show",
    "the",
    "to",
    "which",
    "with",
}


def _embed_url() -> str:
    return os.getenv("LLM_EMBEDDING_URL", "").strip()


def _embed_model() -> str:
    return os.getenv("LLM_EMBEDDING_MODEL", "").strip()


def _embed_api_key() -> str:
    return os.getenv("LLM_EMBEDDING_API_KEY", "").strip()


def _min_semantic_score() -> float:
    return float(os.getenv("SEMANTIC_MIN_SCORE", "0.55"))


def _min_hybrid_score() -> float:
    return float(os.getenv("HYBRID_MIN_SCORE", "0.25"))


def _strict_numeric_currency_hybrid() -> bool:
    return os.getenv("HYBRID_STRICT_NUMERIC_CURRENCY", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _strict_entity_hybrid() -> bool:
    return os.getenv("HYBRID_STRICT_ENTITY", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _min_hybrid_lexical() -> float:
    return float(os.getenv("HYBRID_MIN_LEXICAL", "0.34"))


def _exclude_failed_by_default() -> bool:
    return os.getenv("SEARCH_EXCLUDE_FAILED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _strict_lexical_semantic() -> bool:
    return os.getenv("SEMANTIC_STRICT_LEXICAL", "1").strip().lower() in {"1", "true", "yes", "on"}


def _embed_chunk_chars() -> int:
    return max(240, int(os.getenv("EMBED_CHUNK_CHARS", "650")))


def _embed_chunk_overlap() -> int:
    return max(0, int(os.getenv("EMBED_CHUNK_OVERLAP", "80")))


def _embed_max_chunks() -> int:
    return max(1, int(os.getenv("EMBED_MAX_CHUNKS", "10")))


def _stable_bucket(key: str, dims: int) -> int:
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "little") % dims


def _canonical_token(tok: str) -> str:
    t = (tok or "").strip().lower().strip("._-")
    if not t:
        return ""
    if t in _CURRENCY_ALIASES:
        return _CURRENCY_ALIASES[t]
    if _NUM_TOKEN_RE.match(t):
        try:
            val = float(t)
            if math.isfinite(val):
                return str(int(val)) if val.is_integer() else f"{val:g}"
        except ValueError:
            pass
    return t


def _normalize_text_for_match(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip().lower())
    s = re.sub(r"\b(?:taka|tk)\b|৳", " bdt ", s)
    s = re.sub(r"\b(\d+)\.0+\b", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def _tokenize(text: str) -> list[str]:
    out: list[str] = []
    for raw in _TOKEN_RE.findall(text or ""):
        tok = _canonical_token(raw)
        if tok:
            out.append(tok)
    return out


def _content_tokens(text: str) -> set[str]:
    return {t for t in _tokenize(text) if t not in _STOPWORDS and (len(t) >= 2 or t.isdigit())}


def _lexical_overlap(query: str, corpus: str) -> tuple[float, bool]:
    """Return (ratio_of_query_content_tokens_present, exact_phrase_match)."""
    q_norm = _normalize_text_for_match(query)
    c_norm = _normalize_text_for_match(corpus)
    exact_phrase = bool(q_norm and len(q_norm) >= 4 and q_norm in c_norm)

    q_tokens = _content_tokens(query)
    if not q_tokens:
        return (1.0 if exact_phrase else 0.0), exact_phrase

    c_tokens = _content_tokens(corpus)
    matched = sum(1 for t in q_tokens if t in c_tokens or t in c_norm)
    return matched / float(len(q_tokens)), exact_phrase


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec] if norm > 0 else vec


def _mean_pool(vecs: list[list[float]]) -> list[float]:
    if not vecs:
        return []
    dims = len(vecs[0])
    filtered = [v for v in vecs if len(v) == dims]
    if not filtered:
        return vecs[0]
    acc = [0.0] * dims
    for v in filtered:
        for i, val in enumerate(v):
            acc[i] += val
    n = float(len(filtered))
    return _normalize([x / n for x in acc])


def _split_chunks(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []

    chunk_size = _embed_chunk_chars()
    overlap = min(_embed_chunk_overlap(), chunk_size // 3)
    max_chunks = _embed_max_chunks()
    step = max(1, chunk_size - overlap)

    chunks: list[str] = []
    start = 0
    while start < len(cleaned) and len(chunks) < max_chunks:
        piece = cleaned[start : start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        start += step
    return chunks


def _hash_embed_text(text: str, dims: int = 512) -> list[float]:
    """Fallback-only deterministic feature-hashed vector (not true semantic AI)."""
    vec = [0.0] * dims
    tokens = _tokenize(text)
    if not tokens:
        return vec

    counts = Counter(tokens)
    for tok, cnt in counts.items():
        idx = _stable_bucket(f"w:{tok}", dims)
        vec[idx] += 1.0 + math.log1p(cnt)

    compact = re.sub(r"[^a-z0-9]", "", (text or "").lower())
    for i in range(max(0, len(compact) - 2)):
        gram = compact[i : i + 3]
        idx = _stable_bucket(f"g:{gram}", dims)
        vec[idx] += 0.35

    return _normalize(vec)


def _post_api_embedding(url: str, headers: dict[str, str], model: str, text: str) -> list[float]:
    resp = httpx.post(
        url,
        headers=headers,
        json={"model": model, "input": text},
        timeout=20.0,
    )
    resp.raise_for_status()
    raw_vec = resp.json()["data"][0]["embedding"]
    return _normalize([float(x) for x in raw_vec])


def _embed_chunk_adaptive(
    url: str,
    headers: dict[str, str],
    model: str,
    chunk: str,
    vectors: list[list[float]],
    depth: int = 0,
) -> Exception | None:
    try:
        vectors.append(_post_api_embedding(url, headers, model, chunk))
        return None
    except Exception as exc:
        msg = str(exc).lower()
        is_size_err = (
            "too large" in msg
            or "batch size" in msg
            or "400" in msg
            or "500" in msg
        )
        if not is_size_err or len(chunk) <= 180 or depth >= 4:
            return exc

        mid = len(chunk) // 2
        left = chunk[:mid].strip()
        right = chunk[mid:].strip()
        err_left = _embed_chunk_adaptive(url, headers, model, left, vectors, depth + 1) if left else None
        err_right = _embed_chunk_adaptive(url, headers, model, right, vectors, depth + 1) if right else None
        return err_left or err_right


def _neural_embed_chunks(text: str) -> tuple[str, list[float], list[list[float]]] | None:
    """Compute per-chunk and mean-pooled embeddings via local endpoint or SentenceTransformer."""
    chunks = _split_chunks(text)
    if not chunks:
        return None

    total_chars = sum(len(c) for c in chunks)
    embed_url = _embed_url()
    embed_model = _embed_model()
    api_key = _embed_api_key()

    if embed_url and embed_model:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        url = embed_url.rstrip("/")
        if not url.endswith("/embeddings"):
            url = f"{url}/embeddings"

        t0 = time.perf_counter()
        vectors: list[list[float]] = []
        last_err: Exception | None = None

        for chunk in chunks:
            err = _embed_chunk_adaptive(url, headers, embed_model, chunk, vectors)
            if err is not None:
                last_err = err

        dt = (time.perf_counter() - t0) * 1000
        if vectors:
            pooled = _mean_pool(vectors)
            obs.record_embedding(
                f"api:{embed_model}",
                True,
                dt,
                chars=total_chars,
                dims=len(pooled),
            )
            return f"api:{embed_model}", pooled, vectors

        obs.record_embedding(
            f"api:{embed_model}",
            False,
            dt,
            chars=total_chars,
            error=str(last_err or "empty embedding response"),
        )

    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        model_name = os.getenv("ST_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
        t0 = time.perf_counter()
        model = SentenceTransformer(model_name)
        raw_vecs = model.encode(chunks, normalize_embeddings=True)
        chunk_vecs = [[float(x) for x in v.tolist()] for v in raw_vecs]
        pooled = _mean_pool(chunk_vecs)
        dt = (time.perf_counter() - t0) * 1000
        obs.record_embedding(f"st:{model_name}", True, dt, chars=total_chars, dims=len(pooled))
        return f"st:{model_name}", pooled, chunk_vecs
    except Exception:
        return None


def _embed_text_with_chunks(text: str) -> tuple[str, list[float], list[list[float]]]:
    neural = _neural_embed_chunks(text)
    if neural is not None:
        return neural
    vec = _hash_embed_text(text)
    return "hash-fallback-v1", vec, [vec]


def _embed_text(text: str) -> tuple[str, list[float]]:
    backend, pooled, _ = _embed_text_with_chunks(text)
    return backend, pooled


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _max_chunk_similarity(q_vec: list[float], pooled_vec: list[float], chunk_vecs: list[list[float]]) -> float:
    best = max(0.0, _cosine_similarity(q_vec, pooled_vec))
    for cv in chunk_vecs:
        sim = _cosine_similarity(q_vec, cv)
        if sim > best:
            best = sim
    return best


def ensure_search_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS document_embeddings (
            document_id TEXT PRIMARY KEY,
            embedding_json TEXT NOT NULL,
            chunk_embeddings_json TEXT,
            embed_backend TEXT DEFAULT 'hash-fallback-v1',
            updated_at TEXT
        )
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(document_embeddings)").fetchall()}
    if "embed_backend" not in cols:
        conn.execute(
            "ALTER TABLE document_embeddings ADD COLUMN embed_backend TEXT DEFAULT 'hash-fallback-v1'"
        )
    if "chunk_embeddings_json" not in cols:
        conn.execute(
            "ALTER TABLE document_embeddings ADD COLUMN chunk_embeddings_json TEXT"
        )
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts
            USING fts5(document_id UNINDEXED, filename, raw_text, extracted_text)
            """
        )
    except sqlite3.OperationalError:
        pass


def _summarize_extracted(extracted_obj: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "currency",
        "subtotal",
        "tax",
        "total",
    ):
        val = extracted_obj.get(key)
        if val not in (None, "", []):
            parts.append(f"{key}: {val}")

    items = extracted_obj.get("line_items")
    if isinstance(items, list) and items:
        item_bits: list[str] = []
        for item in items[:15]:
            if isinstance(item, dict):
                desc = item.get("description") or item.get("name") or item.get("item") or ""
                amt = item.get("amount") or item.get("total") or ""
                item_bits.append(f"{desc} ({amt})".strip())
            else:
                item_bits.append(str(item))
        if item_bits:
            parts.append("items: " + "; ".join(item_bits))
    return " | ".join(parts)


def _build_corpus(filename: str, raw_text: str, extracted_json: str) -> str:
    try:
        extracted_obj = json.loads(extracted_json) if extracted_json else {}
    except (TypeError, ValueError):
        extracted_obj = {}

    if isinstance(extracted_obj, dict):
        summary = _summarize_extracted(extracted_obj)
        extracted_text = json.dumps(extracted_obj, ensure_ascii=False)
    else:
        summary = ""
        extracted_text = str(extracted_json or "")

    sections = [filename or ""]
    if summary:
        sections.append(summary)
    if raw_text:
        sections.append(raw_text.strip())
    if extracted_text and extracted_text != "{}":
        sections.append(extracted_text)
    return "\n".join(s for s in sections if s).strip()


def index_document(
    conn: sqlite3.Connection,
    doc_id: str,
    filename: str,
    raw_text: str,
    extracted_json: str,
) -> str:
    ensure_search_tables(conn)
    corpus = _build_corpus(filename, raw_text, extracted_json)
    try:
        extracted_obj = json.loads(extracted_json) if extracted_json else {}
        extracted_text = (
            json.dumps(extracted_obj, ensure_ascii=False)
            if isinstance(extracted_obj, dict)
            else str(extracted_json or "")
        )
    except (TypeError, ValueError):
        extracted_text = str(extracted_json or "")

    try:
        conn.execute("DELETE FROM documents_fts WHERE document_id = ?", (doc_id,))
        conn.execute(
            "INSERT INTO documents_fts (document_id, filename, raw_text, extracted_text) VALUES (?, ?, ?, ?)",
            (doc_id, filename, raw_text or "", extracted_text),
        )
    except sqlite3.OperationalError:
        pass

    backend, vec, chunk_vecs = _embed_text_with_chunks(corpus)
    conn.execute(
        """
        INSERT INTO document_embeddings (document_id, embedding_json, chunk_embeddings_json, embed_backend, updated_at)
        VALUES (?, ?, ?, ?, datetime('now'))
        ON CONFLICT(document_id) DO UPDATE SET
            embedding_json = excluded.embedding_json,
            chunk_embeddings_json = excluded.chunk_embeddings_json,
            embed_backend = excluded.embed_backend,
            updated_at = excluded.updated_at
        """,
        (doc_id, json.dumps(vec), json.dumps(chunk_vecs), backend),
    )
    return backend


def reindex_all_embeddings(conn: sqlite3.Connection, *, only_mismatched: bool = True) -> dict[str, Any]:
    ensure_search_tables(conn)
    target_backend, _ = _embed_text("healthcheck")
    rows = conn.execute(
        """
        SELECT d.id, d.filename, d.raw_text, d.extracted_json, e.embed_backend
        FROM documents d
        LEFT JOIN document_embeddings e ON e.document_id = d.id
        """
    ).fetchall()

    updated = 0
    backends: dict[str, int] = {}
    for r in rows:
        current = r["embed_backend"] or "missing"
        if only_mismatched and current == target_backend:
            backends[current] = backends.get(current, 0) + 1
            continue
        backend = index_document(
            conn,
            r["id"],
            r["filename"],
            r["raw_text"] or "",
            r["extracted_json"] or "{}",
        )
        backends[backend] = backends.get(backend, 0) + 1
        updated += 1

    conn.commit()
    return {
        "total_documents": len(rows),
        "updated": updated,
        "target_backend": target_backend,
        "backends": backends,
    }


def _fts_scores(
    conn: sqlite3.Connection,
    query: str,
    allowed_ids: set[str],
) -> dict[str, float]:
    terms = _tokenize(query)
    if not terms or not allowed_ids:
        return {}

    expanded_terms: list[str] = []
    seen_terms: set[str] = set()
    for t in terms:
        variants = [t]
        if t == "bdt":
            variants.extend(["bdt", "taka", "tk", "৳"])
        elif t.isdigit():
            variants.extend([t, f"{t}.0", f"{t}.00"])
        for v in variants:
            if v not in seen_terms:
                seen_terms.add(v)
                expanded_terms.append(v)

    scores: dict[str, float] = {}
    fts_query = " OR ".join(f'"{t}"' for t in expanded_terms)
    try:
        rows = conn.execute(
            """
            SELECT document_id, bm25(documents_fts) AS rank_score
            FROM documents_fts
            WHERE documents_fts MATCH ?
            LIMIT 100
            """,
            (fts_query,),
        ).fetchall()
        for r in rows:
            doc_id = r["document_id"]
            if doc_id not in allowed_ids:
                continue
            raw_rank = float(r["rank_score"] or 0.0)
            scores[doc_id] = 1.0 / (1.0 + max(0.0, raw_rank))
        if scores:
            return scores
    except sqlite3.OperationalError:
        pass

    placeholders = ",".join("?" for _ in allowed_ids)
    like = f"%{query.strip()}%"
    rows = conn.execute(
        f"""
        SELECT id FROM documents
        WHERE id IN ({placeholders})
          AND (filename LIKE ? OR raw_text LIKE ? OR extracted_json LIKE ?)
        LIMIT 100
        """,
        [*allowed_ids, like, like, like],
    ).fetchall()
    for r in rows:
        scores[r["id"]] = 0.6
    return scores


def search_documents(
    conn: sqlite3.Connection,
    query: str,
    *,
    mode: str = "hybrid",
    status: str | None = None,
    needs_review: int | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    ensure_search_tables(conn)
    q = (query or "").strip()
    mode = (mode or "hybrid").lower()
    min_score = _min_semantic_score()
    hybrid_min_score = _min_hybrid_score()
    hybrid_min_lexical = _min_hybrid_lexical()
    strict_lexical = _strict_lexical_semantic()
    strict_num_curr = _strict_numeric_currency_hybrid()
    strict_entity = _strict_entity_hybrid()
    exclude_failed = _exclude_failed_by_default()

    sql = """
        SELECT id, filename, file_ext, status, page_count, needs_review,
               error_message, raw_text, extracted_json, created_at
        FROM documents
        WHERE 1=1
    """
    params: list[Any] = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    elif exclude_failed:
        sql += " AND status != 'failed'"
    if needs_review is not None:
        sql += " AND needs_review = ?"
        params.append(int(needs_review))

    docs = conn.execute(sql, params).fetchall()
    if not docs:
        return {"query": q, "mode": mode, "min_score": min_score, "results": []}

    allowed_ids = {d["id"] for d in docs}
    if not q:
        return {
            "query": q,
            "mode": "filter",
            "min_score": min_score,
            "results": [
                {
                    "id": d["id"],
                    "filename": d["filename"],
                    "status": d["status"],
                    "needs_review": bool(d["needs_review"]),
                    "score": 1.0,
                    "extracted_json": d["extracted_json"],
                    "created_at": d["created_at"],
                }
                for d in docs[:limit]
            ],
        }

    keyword_scores = _fts_scores(conn, q, allowed_ids) if mode in {"keyword", "hybrid"} else {}
    q_backend, q_vec = _embed_text(q) if mode in {"semantic", "hybrid"} else ("none", [])

    placeholders = ",".join("?" for _ in allowed_ids)
    emb_rows = conn.execute(
        f"""
        SELECT document_id,
               embedding_json,
               chunk_embeddings_json,
               COALESCE(embed_backend, 'hash-fallback-v1') AS embed_backend
        FROM document_embeddings
        WHERE document_id IN ({placeholders})
        """,
        list(allowed_ids),
    ).fetchall()
    emb_map: dict[str, tuple[str, list[float], list[list[float]]]] = {}
    for er in emb_rows:
        try:
            vec = json.loads(er["embedding_json"])
            chunks_raw = er["chunk_embeddings_json"]
            chunk_vecs = json.loads(chunks_raw) if chunks_raw else []
            if not isinstance(chunk_vecs, list):
                chunk_vecs = []
            emb_map[er["document_id"]] = (er["embed_backend"], vec, chunk_vecs)
        except (TypeError, ValueError):
            continue

    scored: list[dict[str, Any]] = []
    below_threshold = 0
    filtered_lexical = 0
    filtered_numeric_currency = 0
    filtered_entity = 0
    q_content_tokens = _content_tokens(q)
    q_num_tokens = {t for t in q_content_tokens if t.isdigit()}
    currency_allowlist = {
        "bdt",
        "usd",
        "eur",
        "gbp",
        "inr",
        "cad",
        "aud",
        "jpy",
        "cny",
        "sgd",
        "aed",
        "sar",
        "chf",
        "hkd",
        "nzd",
        "krw",
        "thb",
        "myr",
    }
    q_curr_tokens = {
        _CURRENCY_ALIASES.get(t, t)
        for t in q_content_tokens
        if t in _CURRENCY_ALIASES or (re.fullmatch(r"[a-z]{3}", t) and t in currency_allowlist)
    }
    entity_field_words = {
        "supplier",
        "vendor",
        "customer",
        "invoice",
        "receipt",
        "amount",
        "subtotal",
        "tax",
        "total",
        "currency",
        "number",
        "date",
    }
    q_entity_tokens = {
        t for t in q_content_tokens if t not in q_num_tokens and t not in q_curr_tokens and t not in entity_field_words
    }
    has_proper_name = bool(re.search(r"\b[A-Z][a-z]{2,}\b", q))
    is_entity_query = ("supplier" in q_content_tokens or "vendor" in q_content_tokens or has_proper_name) and bool(
        q_entity_tokens
    )

    for d in docs:
        doc_id = d["id"]
        corpus = _build_corpus(d["filename"], d["raw_text"] or "", d["extracted_json"] or "")
        extracted_currency = ""
        raw_extracted_json = d["extracted_json"]
        if raw_extracted_json:
            try:
                parsed_ext = json.loads(raw_extracted_json)
                if isinstance(parsed_ext, dict):
                    raw_curr = parsed_ext.get("currency")
                    if isinstance(raw_curr, str) and raw_curr.strip():
                        curr_key = raw_curr.strip().lower()
                        extracted_currency = _CURRENCY_ALIASES.get(curr_key, curr_key)
            except (TypeError, ValueError):
                extracted_currency = ""
        kw = keyword_scores.get(doc_id, 0.0)
        lex_ratio, exact_phrase = _lexical_overlap(q, corpus)
        c_tokens = _content_tokens(corpus)
        c_norm = _normalize_text_for_match(corpus)

        sem = 0.0
        backend_used = q_backend
        if q_vec:
            stored = emb_map.get(doc_id)
            if stored is None or stored[0] != q_backend or len(stored[1]) != len(q_vec):
                backend_used, doc_vec, chunk_vecs = _embed_text_with_chunks(corpus)
            else:
                backend_used, doc_vec, chunk_vecs = stored
            sem = _max_chunk_similarity(q_vec, doc_vec, chunk_vecs)

        if mode == "keyword":
            score = kw
            if score <= 0.0:
                continue
        elif mode == "semantic":
            # Guard against false-positive cosine matches on unrelated invoices.
            if strict_lexical and q_content_tokens and lex_ratio == 0.0 and not exact_phrase:
                filtered_lexical += 1
                continue
            calibrated_sem = sem * (0.85 + 0.15 * lex_ratio) + (0.04 if exact_phrase else 0.0)
            score = min(1.0, calibrated_sem)
            if score < min_score and not exact_phrase:
                below_threshold += 1
                continue
        else:
            if strict_num_curr and (q_num_tokens or q_curr_tokens):
                missing_num = any(n not in c_tokens and n not in c_norm for n in q_num_tokens)
                missing_curr = any(c not in c_tokens and c not in c_norm for c in q_curr_tokens)
                structured_curr_mismatch = bool(
                    q_curr_tokens and (not extracted_currency or extracted_currency not in q_curr_tokens)
                )
                if missing_num or missing_curr or structured_curr_mismatch:
                    filtered_numeric_currency += 1
                    continue
            if strict_entity and q_entity_tokens and not exact_phrase:
                entity_matched = any(t in c_tokens or t in c_norm for t in q_entity_tokens)
                if is_entity_query and not entity_matched:
                    filtered_entity += 1
                    continue
                if lex_ratio < hybrid_min_lexical and not entity_matched:
                    filtered_lexical += 1
                    continue
            score = 0.55 * kw + 0.45 * sem
            if score < hybrid_min_score and not exact_phrase:
                below_threshold += 1
                continue

        scored.append(
            {
                "id": doc_id,
                "filename": d["filename"],
                "status": d["status"],
                "needs_review": bool(d["needs_review"]),
                "score": round(score, 4),
                "keyword_score": round(kw, 4),
                "semantic_score": round(sem, 4),
                "lexical_overlap": round(lex_ratio, 4),
                "exact_phrase": exact_phrase,
                "embedding_backend": backend_used,
                "extracted_json": d["extracted_json"],
                "created_at": d["created_at"],
            }
        )

    scored.sort(key=lambda item: item["score"], reverse=True)
    return {
        "query": q,
        "mode": mode,
        "min_score": min_score,
        "hybrid_min_score": hybrid_min_score,
        "strict_lexical": strict_lexical,
        "strict_numeric_currency_hybrid": strict_num_curr,
        "strict_entity_hybrid": strict_entity,
        "hybrid_min_lexical": hybrid_min_lexical,
        "exclude_failed": exclude_failed,
        "below_threshold_count": below_threshold,
        "filtered_lexical_count": filtered_lexical,
        "filtered_numeric_currency_count": filtered_numeric_currency,
        "filtered_entity_count": filtered_entity,
        "embedding_backend": q_backend,
        "results": scored[:limit],
    }
