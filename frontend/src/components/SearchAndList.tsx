"use client";

import { useState } from "react";
import type { DocumentRecord, SearchMode } from "@/types/document";

interface Props {
  documents: DocumentRecord[];
  selectedId: string | null;
  statusFilter: string;
  reviewOnly: boolean;
  onSelect: (id: string) => void;
  onStatusChange: (status: string) => void;
  onReviewOnlyChange: (val: boolean) => void;
  onSearch: (query: string, mode: SearchMode) => Promise<void>;
  onResetSearch: () => void;
}

export function SearchAndList({
  documents,
  selectedId,
  statusFilter,
  reviewOnly,
  onSelect,
  onStatusChange,
  onReviewOnlyChange,
  onSearch,
  onResetSearch,
}: Props) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [searching, setSearching] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSearching(true);
    try {
      if (!query.trim()) {
        onResetSearch();
      } else {
        await onSearch(query.trim(), mode);
      }
    } finally {
      setSearching(false);
    }
  }

  return (
    <section className="card">
      <h2 style={{ marginTop: 0, fontSize: 16 }}>2. Search & Queue</h2>
      <form onSubmit={handleSubmit} style={{ marginBottom: 12 }}>
        <div className="row" style={{ marginBottom: 8 }}>
          <input
            type="text"
            value={query}
            placeholder="Search vendor, INV-5001, UPS..."
            onChange={(e) => setQuery(e.target.value)}
            style={{
              flex: 1,
              background: "var(--bg)",
              color: "var(--text)",
              border: "1px solid var(--border)",
              borderRadius: 8,
              padding: "8px 10px",
            }}
          />
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as SearchMode)}
            style={{ width: 112 }}
          >
            <option value="hybrid">Hybrid</option>
            <option value="keyword">Keyword</option>
            <option value="semantic">Semantic</option>
          </select>
        </div>
        <div className="row">
          <button className="btn primary" type="submit" disabled={searching}>
            {searching ? "Searching..." : "Search"}
          </button>
          <button
            className="btn"
            type="button"
            onClick={() => {
              setQuery("");
              onResetSearch();
            }}
          >
            Reset
          </button>
        </div>
      </form>

      <div className="row" style={{ marginBottom: 12 }}>
        <select
          value={statusFilter}
          onChange={(e) => onStatusChange(e.target.value)}
          style={{ width: "auto" }}
        >
          <option value="all">All statuses</option>
          <option value="queued">Queued</option>
          <option value="processing">Processing</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
        </select>
        <label className="row" style={{ fontSize: 12, color: "var(--muted)" }}>
          <input
            type="checkbox"
            checked={reviewOnly}
            onChange={(e) => onReviewOnlyChange(e.target.checked)}
          />
          Needs review
        </label>
      </div>

      <div>
        {documents.length === 0 && (
          <p style={{ color: "var(--muted)", fontSize: 13 }}>No matching documents.</p>
        )}
        {documents.map((doc) => (
          <button
            key={doc.id}
            className={`doc-item ${doc.id === selectedId ? "selected" : ""}`}
            onClick={() => onSelect(doc.id)}
          >
            <div className="row" style={{ justifyContent: "space-between" }}>
              <strong style={{ fontSize: 13, wordBreak: "break-word" }}>{doc.filename}</strong>
              <span className={`badge ${doc.status}`}>{doc.status}</span>
            </div>
            <div className="row" style={{ marginTop: 6, fontSize: 12, color: "var(--muted)" }}>
              <span>{doc.extracted?.invoice_number || "No INV#"}</span>
              {doc.needs_review && <span className="badge review">Needs Review</span>}
              {typeof doc.score === "number" && <span>score {doc.score.toFixed(3)}</span>}
            </div>
          </button>
        ))}
      </div>
    </section>
  );
}
