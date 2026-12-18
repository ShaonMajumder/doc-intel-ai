export type DocStatus = "queued" | "processing" | "completed" | "failed" | string;
export type SearchMode = "hybrid" | "keyword" | "semantic";

export interface LineItem {
  description?: string | null;
  quantity?: number | null;
  unit_price?: number | null;
  amount?: number | null;
}

export interface ExtractedInvoice {
  invoice_number?: string | null;
  invoice_date?: string | null;
  supplier_name?: string | null;
  customer_name?: string | null;
  subtotal?: number | null;
  tax?: number | null;
  total?: number | null;
  currency?: string | null;
  line_items?: LineItem[];
  _extractor?: string;
}

export interface ValidationIssue {
  code?: string;
  field?: string;
  message: string;
  severity?: "error" | "warning" | string;
}

export interface DocumentRecord {
  id: string;
  filename: string;
  status: DocStatus;
  needs_review?: boolean;
  created_at?: string;
  updated_at?: string;
  raw_text?: string | null;
  extracted?: ExtractedInvoice | null;
  extracted_json?: string | ExtractedInvoice | null;
  validation_errors?: Array<string | ValidationIssue> | null;
  errors?: Array<string | ValidationIssue> | null;
  score?: number;
}

export interface SearchResponse {
  results?: DocumentRecord[];
  documents?: DocumentRecord[];
  items?: DocumentRecord[];
}
