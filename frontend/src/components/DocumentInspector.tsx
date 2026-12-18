"use client";

import { useEffect, useState } from "react";
import { reprocessDocument, saveCorrections } from "@/lib/api";
import type { DocumentRecord, ExtractedInvoice } from "@/types/document";

interface Props {
  document: DocumentRecord | null;
  onUpdated: (doc: DocumentRecord) => void;
}

const EMPTY_FORM: ExtractedInvoice = {
  invoice_number: "",
  invoice_date: "",
  supplier_name: "",
  customer_name: "",
  subtotal: null,
  tax: null,
  total: null,
  currency: "USD",
};

export function DocumentInspector({ document, onUpdated }: Props) {
  const [form, setForm] = useState<ExtractedInvoice>(EMPTY_FORM);
  const [showOcr, setShowOcr] = useState(false);
  const [showJson, setShowJson] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!document) return;
    const ext = document.extracted || {};
    setForm({
      invoice_number: ext.invoice_number ?? "",
      invoice_date: ext.invoice_date ?? "",
      supplier_name: ext.supplier_name ?? "",
      customer_name: ext.customer_name ?? "",
      subtotal: ext.subtotal ?? null,
      tax: ext.tax ?? null,
      total: ext.total ?? null,
      currency: ext.currency ?? "USD",
      line_items: ext.line_items ?? [],
    });
    setMessage(null);
  }, [document]);

  if (!document) {
    return (
      <section className="card">
        <p style={{ color: "var(--muted)", margin: 0 }}>
          Select a document from the queue or upload files to inspect extracted fields and validation rules.
        </p>
      </section>
    );
  }

  const errors = (document.validation_errors || []) as string[];

  function setNum(field: "subtotal" | "tax" | "total", raw: string) {
    const parsed = raw.trim() === "" ? null : Number(raw);
    setForm((prev) => ({ ...prev, [field]: Number.isNaN(parsed) ? null : parsed }));
  }

  async function handleSave(clearReview: boolean) {
    if (!document) return;
    setSaving(true);
    setMessage(null);
    try {
      const updated = await saveCorrections(document.id, form, clearReview);
      onUpdated(updated);
      setMessage(clearReview ? "Corrections saved & review cleared." : "Corrections saved.");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Failed to save corrections");
    } finally {
      setSaving(false);
    }
  }

  async function handleReprocess() {
    if (!document) return;
    setReprocessing(true);
    setMessage(null);
    try {
      await reprocessDocument(document.id);
      onUpdated({ ...document, status: "queued" });
      setMessage("Document re-queued for background processing.");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Reprocess failed");
    } finally {
      setReprocessing(false);
    }
  }

  return (
    <section className="card">
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 14 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>{document.filename}</h2>
          <div className="row" style={{ marginTop: 6 }}>
            <span className={`badge ${document.status}`}>{document.status}</span>
            {document.needs_review && <span className="badge review">Needs Manual Review</span>}
            {document.extracted?._extractor && (
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                Extractor: {document.extracted._extractor}
              </span>
            )}
          </div>
        </div>
        <div className="row">
          <button className="btn" onClick={() => setShowOcr((v) => !v)}>
            {showOcr ? "Hide OCR Text" : "Show OCR Text"}
          </button>
          <button className="btn" onClick={() => setShowJson((v) => !v)}>
            {showJson ? "Hide JSON" : "Show JSON"}
          </button>
          <button className="btn" disabled={reprocessing} onClick={handleReprocess}>
            {reprocessing ? "Re-queuing..." : "Reprocess"}
          </button>
        </div>
      </div>

      {errors.length > 0 && (
        <div className="errors">
          <strong style={{ fontSize: 13 }}>Validation Errors ({errors.length})</strong>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 13 }}>
            {errors.map((err, i) => (
              <li key={i}>{err}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="form-grid">
        <div className="field">
          <label>Invoice Number</label>
          <input
            value={form.invoice_number ?? ""}
            onChange={(e) => setForm({ ...form, invoice_number: e.target.value || null })}
          />
        </div>
        <div className="field">
          <label>Invoice Date</label>
          <input
            value={form.invoice_date ?? ""}
            onChange={(e) => setForm({ ...form, invoice_date: e.target.value || null })}
          />
        </div>
        <div className="field">
          <label>Supplier Name</label>
          <input
            value={form.supplier_name ?? ""}
            onChange={(e) => setForm({ ...form, supplier_name: e.target.value || null })}
          />
        </div>
        <div className="field">
          <label>Customer Name</label>
          <input
            value={form.customer_name ?? ""}
            onChange={(e) => setForm({ ...form, customer_name: e.target.value || null })}
          />
        </div>
        <div className="field">
          <label>Subtotal</label>
          <input
            type="number"
            step="0.01"
            value={form.subtotal ?? ""}
            onChange={(e) => setNum("subtotal", e.target.value)}
          />
        </div>
        <div className="field">
          <label>Tax</label>
          <input
            type="number"
            step="0.01"
            value={form.tax ?? ""}
            onChange={(e) => setNum("tax", e.target.value)}
          />
        </div>
        <div className="field">
          <label>Total</label>
          <input
            type="number"
            step="0.01"
            value={form.total ?? ""}
            onChange={(e) => setNum("total", e.target.value)}
          />
        </div>
        <div className="field">
          <label>Currency</label>
          <input
            value={form.currency ?? ""}
            onChange={(e) => setForm({ ...form, currency: e.target.value || null })}
          />
        </div>
      </div>

      <div className="row" style={{ marginTop: 14 }}>
        <button className="btn primary" disabled={saving} onClick={() => handleSave(true)}>
          {saving ? "Saving..." : "Save & Approve"}
        </button>
        <button className="btn" disabled={saving} onClick={() => handleSave(false)}>
          Save Draft
        </button>
        {message && <span style={{ fontSize: 13, color: "var(--accent)" }}>{message}</span>}
      </div>

      {showOcr && (
        <div style={{ marginTop: 16 }}>
          <h3 style={{ fontSize: 14, marginBottom: 6 }}>Extracted / OCR Text</h3>
          <pre className="pre">{document.raw_text || "(No OCR text recorded)"}</pre>
        </div>
      )}

      {showJson && (
        <div style={{ marginTop: 16 }}>
          <h3 style={{ fontSize: 14, marginBottom: 6 }}>Structured JSON</h3>
          <pre className="pre">{JSON.stringify(document.extracted ?? {}, null, 2)}</pre>
        </div>
      )}
    </section>
  );
}
