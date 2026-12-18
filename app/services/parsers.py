from __future__ import annotations

import io
import os
import re
import shutil
from pathlib import Path
from typing import Tuple

import pandas as pd
from PIL import Image, ImageChops, ImageFilter, ImageOps
from pypdf import PdfReader

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None  # type: ignore[assignment]

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}

_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
_INVOICE_HINTS = (
    "invoice",
    "receipt",
    "inv",
    "rec",
    "supplier",
    "vendor",
    "customer",
    "bill",
    "subtotal",
    "tax",
    "vat",
    "total",
    "usd",
    "bdt",
    "eur",
    "gbp",
    "inr",
    "qty",
    "amount",
    "date",
)


def _configure_tesseract() -> str | None:
    if pytesseract is None:
        return None
    candidates = [
        os.getenv("TESSERACT_CMD"),
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            pytesseract.pytesseract.tesseract_cmd = candidate
            return candidate
    return None


def _clean_ocr_text(text: str) -> str:
    lines: list[str] = []
    for raw_line in (text or "").splitlines():
        line = " ".join(raw_line.split()).strip()
        if not line:
            continue
        alnum = sum(ch.isalnum() for ch in line)
        if alnum < 3:
            continue
        tokens = line.split()
        short_tokens = sum(1 for t in tokens if len(re.sub(r"\W", "", t)) <= 2)
        if len(tokens) >= 5 and (short_tokens / len(tokens)) > 0.65:
            continue
        lines.append(line)
    return "\n".join(lines)


def _score_ocr_text(text: str) -> float:
    if not text:
        return -1e9
    lower = text.lower()
    words = _WORD_RE.findall(text)
    nums = _NUM_RE.findall(text)
    tokens = text.split()

    short_ratio = (
        sum(1 for t in tokens if len(re.sub(r"\W", "", t)) <= 2) / max(len(tokens), 1)
    )
    slash_noise = text.count("\\") + text.count("/") + text.count("|")
    hint_hits = sum(1 for h in _INVOICE_HINTS if h in lower)

    return (
        hint_hits * 40.0
        + min(len(words), 30) * 6.0
        + min(len(nums), 15) * 10.0
        - slash_noise * 8.0
        - (short_ratio * 80.0 if len(tokens) > 8 else 0.0)
        - max(0, len(text) - 800) * 0.25
    )


def _suppress_stripes_numpy(gray: Image.Image) -> list[tuple[str, Image.Image]]:
    arr = np.asarray(gray, dtype=np.float32)
    h, w = arr.shape
    variants: list[tuple[str, Image.Image]] = [("gray", gray)]

    # 1. Dark-ink isolation: light gray diagonal lines (~215-245) get crushed to white
    ink_only = np.where(arr < 150.0, arr, 255.0).astype(np.uint8)
    variants.append(("ink_150", Image.fromarray(ink_only, mode="L")))

    ink_strict = np.where(arr < 120.0, 0.0, 255.0).astype(np.uint8)
    variants.append(("ink_120", Image.fromarray(ink_strict, mode="L")))

    # 2. Row-wise median background lift (helps when text is horizontal and stripes are angled)
    row_bg = np.median(arr, axis=1, keepdims=True)
    row_norm = np.clip((arr - row_bg) + 220.0, 0, 255).astype(np.uint8)
    variants.append(("row_norm", Image.fromarray(row_norm, mode="L")))

    # 3. Upper-left crop where invoice header/totals often sit on noisy full-page scans
    if w > 900 and h > 900:
        crop = arr[: int(h * 0.72), : int(w * 0.62)]
        crop_ink = np.where(crop < 155.0, 0.0, 255.0).astype(np.uint8)
        variants.append(("crop_ink", Image.fromarray(crop_ink, mode="L")))

    return variants


def _preprocess_variants(img: Image.Image) -> list[tuple[str, Image.Image]]:
    base = ImageOps.exif_transpose(img).convert("L")
    w, h = base.size
    if max(w, h) < 1800:
        base = base.resize((w * 2, h * 2), Image.Resampling.LANCZOS)

    if np is not None:
        return _suppress_stripes_numpy(base)

    bg = base.filter(ImageFilter.GaussianBlur(radius=25))
    lifted = ImageOps.autocontrast(ImageChops.invert(ImageChops.difference(base, bg)), cutoff=2)
    return [("gray", base), ("lifted", lifted)]


def _ocr_image(img: Image.Image) -> str:
    if _configure_tesseract() is None or pytesseract is None:
        return ""

    best_text = ""
    best_score = -1e9
    configs = (
        "--oem 3 --psm 6 -c preserve_interword_spaces=1",
        "--oem 3 --psm 4 -c preserve_interword_spaces=1",
    )

    for _, variant in _preprocess_variants(img):
        for cfg in configs:
            try:
                raw = pytesseract.image_to_string(variant, config=cfg) or ""
            except Exception:
                continue
            cleaned = _clean_ocr_text(raw)
            score = _score_ocr_text(cleaned)
            if score > best_score:
                best_score = score
                best_text = cleaned

    return best_text


def _render_pdf_page_images(path: Path, page_index: int, reader: PdfReader) -> list[Image.Image]:
    """Render a scanned PDF page using the first available backend."""
    # 1. PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        try:
            pix = doc[page_index].get_pixmap(dpi=250)
            return [Image.open(io.BytesIO(pix.tobytes("png")))]
        finally:
            doc.close()
    except Exception:
        pass

    # 2. pypdfium2
    try:
        import pypdfium2 as pdfium  # type: ignore

        pdf = pdfium.PdfDocument(str(path))
        try:
            page = pdf[page_index]
            bitmap = page.render(scale=3.0)
            return [bitmap.to_pil()]
        finally:
            pdf.close()
    except Exception:
        pass

    # 3. pdf2image (requires Poppler)
    try:
        from pdf2image import convert_from_path  # type: ignore

        imgs = convert_from_path(str(path), dpi=250, first_page=page_index + 1, last_page=page_index + 1)
        if imgs:
            return imgs
    except Exception:
        pass

    # 4. Embedded raster images directly from pypdf (zero extra renderer needed)
    extracted: list[Image.Image] = []
    try:
        page = reader.pages[page_index]
        for img_file in getattr(page, "images", []):
            try:
                extracted.append(Image.open(io.BytesIO(img_file.data)))
            except Exception:
                continue
    except Exception:
        pass

    return extracted


def _ocr_pdf_page(path: Path, page_index: int, reader: PdfReader) -> str:
    texts: list[str] = []
    for img in _render_pdf_page_images(path, page_index, reader):
        txt = _ocr_image(img)
        if txt:
            texts.append(txt)
    return "\n".join(texts).strip()


def parse_document(file_path: Path) -> Tuple[str, int]:
    path = Path(file_path)
    ext = path.suffix.lower()

    if ext == ".pdf":
        reader = PdfReader(str(path))
        pages = len(reader.pages)
        chunks: list[str] = []
        has_any_text = False

        for i, page in enumerate(reader.pages, 1):
            txt = (page.extract_text() or "").strip()
            if not txt:
                txt = _ocr_pdf_page(path, i - 1, reader)
            if txt:
                has_any_text = True
                chunks.append(f"--- PAGE {i} ---\n{txt}".strip())

        if not has_any_text:
            return f"[Scanned PDF: {pages} pages - OCR unavailable or blank]", max(pages, 1)
        return "\n".join(chunks).strip(), max(pages, 1)

    if ext == ".csv":
        return pd.read_csv(path).to_csv(index=False), 1

    if ext in {".xlsx", ".xls"}:
        sheets = pd.read_excel(path, sheet_name=None)
        return "\n".join(f"=== {k} ===\n" + v.to_csv(index=False) for k, v in sheets.items()), max(len(sheets), 1)

    if ext in IMAGE_EXTS:
        with Image.open(path) as img:
            frames = getattr(img, "n_frames", 1) or 1
            size = img.size
            text = _ocr_image(img)
        if not text:
            return f"[OCR unavailable or blank for {path.name} {size[0]}x{size[1]}]", frames
        return text, frames

    raise ValueError(f"Unsupported extension: {ext}")
