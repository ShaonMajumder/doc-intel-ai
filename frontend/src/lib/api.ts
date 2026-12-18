import type { DocumentRecord, ExtractedInvoice, SearchMode } from "@/types/document";

function parseExtracted(doc: DocumentRecord): ExtractedInvoice | null {
  if (doc.extracted && typeof doc.extracted === "object") {
    return doc.extracted;
  }
  if (typeof doc.extracted_json === "string" && doc.extracted_json.trim()) {
    try {
      return JSON.parse(doc.extracted_json) as ExtractedInvoice;
    } catch {
      return null;
    }
  }
  if (doc.extracted_json && typeof doc.extracted_json === "object") {
    return doc.extracted_json;
  }
  return null;
}

function normalizeDoc(raw: DocumentRecord): DocumentRecord {
  const rawErrors = raw.validation_errors ?? raw.errors ?? [];
  const normalizedErrors = Array.isArray(rawErrors)
    ? rawErrors.map((e) => (typeof e === "string" ? e : e.message || JSON.stringify(e)))
    : [];
  return {
    ...raw,
    extracted: parseExtracted(raw),
    validation_errors: normalizedErrors,
  };
}

export async function listDocuments(params?: {
  status?: string;
  needsReview?: boolean;
}): Promise<DocumentRecord[]> {
  const qs = new URLSearchParams();
  if (params?.status && params.status !== "all") qs.set("status", params.status);
  if (params?.needsReview) qs.set("needs_review", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await fetch(`/api/documents${suffix}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to load documents (${res.status})`);
  const data = await res.json();
  const list: DocumentRecord[] = Array.isArray(data)
    ? data
    : data.documents || data.items || data.results || [];
  return list.map(normalizeDoc);
}

export async function getDocument(id: string): Promise<DocumentRecord> {
  const res = await fetch(`/api/documents/${encodeURIComponent(id)}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to load document (${res.status})`);
  const data = await res.json();
  return normalizeDoc(data.document || data);
}

export async function uploadDocuments(files: File[]): Promise<DocumentRecord[]> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  const res = await fetch("/api/documents/upload", {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Upload failed (${res.status})`);
  }
  const data = await res.json();
  const uploaded: DocumentRecord[] = data.uploaded || data.documents || data.items || [];
  return uploaded.map(normalizeDoc);
}

export async function searchDocuments(
  query: string,
  mode: SearchMode = "hybrid",
  status?: string
): Promise<DocumentRecord[]> {
  const qs = new URLSearchParams({ q: query, mode });
  if (status && status !== "all") qs.set("status", status);
  const res = await fetch(`/api/search?${qs.toString()}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Search failed (${res.status})`);
  const data = await res.json();
  const list = data.results || data.documents || data.items || [];
  return list.map(normalizeDoc);
}

export async function saveCorrections(
  id: string,
  extracted: ExtractedInvoice,
  clearReview = true
): Promise<DocumentRecord> {
  const payload = { extracted, needs_review: !clearReview };
  const endpoints: Array<{ url: string; method: "POST" | "PATCH" }> = [
    { url: `/api/documents/${encodeURIComponent(id)}/corrections`, method: "POST" },
    { url: `/api/documents/${encodeURIComponent(id)}`, method: "PATCH" },
  ];

  let lastErr = "Failed to save corrections";
  for (const ep of endpoints) {
    const res = await fetch(ep.url, {
      method: ep.method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      const data = await res.json();
      return normalizeDoc(data.document || data);
    }
    if (res.status !== 404 && res.status !== 405) {
      lastErr = await res.text();
      break;
    }
  }
  throw new Error(lastErr);
}

export async function reprocessDocument(id: string): Promise<void> {
  const endpoints = [
    `/api/documents/${encodeURIComponent(id)}/reprocess`,
    `/api/documents/${encodeURIComponent(id)}/retry`,
  ];
  for (const url of endpoints) {
    const res = await fetch(url, { method: "POST" });
    if (res.ok) return;
    if (res.status !== 404 && res.status !== 405) {
      throw new Error(`Reprocess failed (${res.status})`);
    }
  }
  throw new Error("Reprocess endpoint unavailable");
}
