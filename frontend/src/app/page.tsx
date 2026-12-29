"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { DocumentInspector } from "@/components/DocumentInspector";
import { SearchAndList } from "@/components/SearchAndList";
import { UploadPanel } from "@/components/UploadPanel";
import { getDocument, listDocuments, searchDocuments } from "@/lib/api";
import type { DocumentRecord, SearchMode } from "@/types/document";

export default function HomePage() {
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [reviewOnly, setReviewOnly] = useState(false);
  const [searchActive, setSearchActive] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const refreshDocuments = useCallback(async () => {
    try {
      const items = await listDocuments();
      setDocs(items);
      setBannerError(null);
      setSelectedId((prev) => prev ?? items[0]?.id ?? null);
    } catch (e) {
      setBannerError(e instanceof Error ? e.message : "Failed to reach FastAPI backend");
    }
  }, []);

  useEffect(() => {
    refreshDocuments();
  }, [refreshDocuments]);

  // Poll active background jobs every 2 seconds
  useEffect(() => {
    const hasActive = docs.some((d) => d.status === "queued" || d.status === "processing");
    if (!hasActive) return;
    const timer = setInterval(() => {
      if (!searchActive) {
        refreshDocuments();
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [docs, searchActive, refreshDocuments]);

  async function handleSelect(id: string) {
    setSelectedId(id);
    try {
      const fresh = await getDocument(id);
      setDocs((prev) => prev.map((d) => (d.id === id ? fresh : d)));
    } catch {
      // Keep existing list item if detail fetch is transient
    }
  }

  async function handleSearch(query: string, mode: SearchMode) {
    const results = await searchDocuments(query, mode, statusFilter);
    setDocs(results);
    setSearchActive(true);
    if (results[0]) setSelectedId(results[0].id);
  }

  function handleResetSearch() {
    setSearchActive(false);
    refreshDocuments();
  }

  const visibleDocs = useMemo(() => {
    return docs.filter((d) => {
      if (statusFilter !== "all" && d.status !== statusFilter) return false;
      if (reviewOnly && !d.needs_review) return false;
      return true;
    });
  }, [docs, statusFilter, reviewOnly]);

  const selectedDoc = useMemo(
    () => docs.find((d) => d.id === selectedId) ?? visibleDocs[0] ?? null,
    [docs, selectedId, visibleDocs]
  );

  function handleUpdated(updated: DocumentRecord) {
    setDocs((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
  }

  return (
    <main className="container">
      <div className="header">
        <div>
          <h1 style={{ margin: 0, fontSize: 22 }}>Document Intelligence Console</h1>
          <p style={{ margin: "4px 0 0", color: "var(--muted)", fontSize: 13 }}>
            Next.js Task 6 interface wired to FastAPI (:8003) via `/api/*` rewrites
          </p>
        </div>
        <button className="btn" onClick={refreshDocuments}>
          Refresh Queue
        </button>
      </div>

      {bannerError && (
        <div className="errors">
          Backend error: {bannerError} (ensure FastAPI is running on <code>127.0.0.1:8003</code>)
        </div>
      )}

      <div className="grid">
        <div>
          <UploadPanel
            onUploaded={(created) => {
              setSearchActive(false);
              if (created[0]) setSelectedId(created[0].id);
              refreshDocuments();
            }}
          />
          <SearchAndList
            documents={visibleDocs}
            selectedId={selectedDoc?.id ?? null}
            statusFilter={statusFilter}
            reviewOnly={reviewOnly}
            onSelect={handleSelect}
            onStatusChange={setStatusFilter}
            onReviewOnlyChange={setReviewOnly}
            onSearch={handleSearch}
            onResetSearch={handleResetSearch}
          />
        </div>

        <DocumentInspector document={selectedDoc} onUpdated={handleUpdated} />
      </div>
    </main>
  );
}
