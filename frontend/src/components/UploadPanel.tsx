"use client";

import { useRef, useState } from "react";
import { uploadDocuments } from "@/lib/api";
import type { DocumentRecord } from "@/types/document";

const ACCEPTED = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

interface Props {
  onUploaded: (docs: DocumentRecord[]) => void;
}

export function UploadPanel({ onUploaded }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function addFiles(incoming: FileList | null) {
    if (!incoming) return;
    setError(null);
    setFiles((prev) => [...prev, ...Array.from(incoming)]);
  }

  async function handleUpload() {
    if (!files.length) return;
    setUploading(true);
    setError(null);
    try {
      const created = await uploadDocuments(files);
      setFiles([]);
      onUploaded(created);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  return (
    <section className="card" style={{ marginBottom: 16 }}>
      <h2 style={{ marginTop: 0, fontSize: 16 }}>1. Upload Documents</h2>
      <div
        className={`dropzone ${dragging ? "active" : ""}`}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          addFiles(e.dataTransfer.files);
        }}
      >
        <p style={{ margin: 0, fontWeight: 600 }}>Drop PDF, JPG, PNG, TIFF, XLSX, XLS, or CSV files</p>
        <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 12 }}>
          or click to browse multiple files
        </p>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED}
          style={{ display: "none" }}
          onChange={(e) => addFiles(e.target.files)}
        />
      </div>

      {files.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 6 }}>
            Staged ({files.length}): {files.map((f) => f.name).join(", ")}
          </div>
          <div className="row">
            <button className="btn primary" disabled={uploading} onClick={handleUpload}>
              {uploading ? "Uploading..." : "Upload & Queue"}
            </button>
            <button className="btn" disabled={uploading} onClick={() => setFiles([])}>
              Clear
            </button>
          </div>
        </div>
      )}

      {error && (
        <p style={{ color: "#fca5a5", fontSize: 13, marginBottom: 0 }}>{error}</p>
      )}
    </section>
  );
}
