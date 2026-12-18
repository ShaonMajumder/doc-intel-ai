import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Doc Intelligence — Task 6 Next.js Console",
  description:
    "Upload invoices, track OCR/LLM processing, inspect validation errors, save corrections, and search documents.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
