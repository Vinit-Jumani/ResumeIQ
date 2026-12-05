"""PDF/DOCX text and hyperlink extraction with optional OCR fallback."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pymupdf as fitz
from docx import Document
from docx.opc.exceptions import PackageNotFoundError

MAX_FILE_BYTES = 10 * 1024 * 1024


def _block_text(block):
    if len(block) < 5 or not isinstance(block[4], str):
        return ""
    return block[4].strip()


def _order_pdf_blocks(page):
    """Approximate reading order for one- and two-column PDF pages."""
    blocks = [b for b in page.get_text("blocks") if _block_text(b)]
    if not blocks:
        return ""
    width = page.rect.width
    # Identify a plausible vertical gutter from the largest gap between block centers.
    centers = sorted((float(b[0]) + float(b[2])) / 2 for b in blocks)
    gaps = [(centers[i + 1] - centers[i], (centers[i + 1] + centers[i]) / 2) for i in range(len(centers) - 1)]
    plausible = [(gap, split) for gap, split in gaps if gap >= max(45, width * 0.075) and width * 0.25 < split < width * 0.75]
    if not plausible:
        blocks.sort(key=lambda b: (round(float(b[1]) / 5), float(b[0])))
        return "\n".join(_block_text(b) for b in blocks)
    _, split = max(plausible, key=lambda x: x[0])
    left, right, spanning = [], [], []
    for block in blocks:
        x0, y0, x1, y1 = map(float, block[:4])
        if x0 < split < x1 and (x1 - x0) > width * 0.62:
            spanning.append(block)
        elif (x0 + x1) / 2 <= split:
            left.append(block)
        else:
            right.append(block)
    # If the split would produce a tiny false column, retain normal top-down order.
    if min(len(left), len(right)) < 2:
        blocks.sort(key=lambda b: (round(float(b[1]) / 5), float(b[0])))
        return "\n".join(_block_text(b) for b in blocks)
    left.sort(key=lambda b: (float(b[1]), float(b[0])))
    right.sort(key=lambda b: (float(b[1]), float(b[0])))
    spanning.sort(key=lambda b: float(b[1]))
    # Common resume layout: full-width header followed by left and right columns.
    header = [b for b in spanning if float(b[1]) <= page.rect.height * 0.22]
    footer = [b for b in spanning if b not in header]
    ordered = header + left + right + footer
    return "\n".join(_block_text(b) for b in ordered)


def _pdf_links(page):
    links = []
    for item in page.get_links():
        uri = (item.get("uri") or "").strip()
        if not uri:
            continue
        label = ""
        try:
            rect = fitz.Rect(item.get("from"))
            label = page.get_textbox(rect).strip()
        except Exception:
            pass
        links.append({"label": label or uri, "url": uri})
    return links


def _extract_pdf(raw: bytes, enable_ocr=True):
    page_texts, links = [], []
    scanned_pages = []
    try:
        with fitz.open(stream=raw, filetype="pdf") as pdf:
            if getattr(pdf, "needs_pass", False) or getattr(pdf, "is_encrypted", False):
                raise ValueError("This PDF is password-protected. Please upload an unlocked PDF or DOCX file.")
            if len(pdf) == 0:
                raise ValueError("The uploaded PDF contains no pages.")
            for page_number, page in enumerate(pdf, start=1):
                text = _order_pdf_blocks(page)
                page_texts.append(text)
                links.extend(_pdf_links(page))
                if len(re.sub(r"\s", "", text)) < 35:
                    scanned_pages.append(page_number)
    except ValueError:
        raise
    except (fitz.FileDataError, RuntimeError) as exc:
        raise ValueError("The uploaded PDF appears to be corrupted or unreadable. Please re-export it and try again.") from exc

    ocr_used = False
    ocr_error = ""
    if scanned_pages and enable_ocr:
        try:
            import os
            import pytesseract
            from PIL import Image
            configured_tesseract = os.environ.get("TESSERACT_CMD", "").strip()
            default_windows_tesseract = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            if configured_tesseract:
                pytesseract.pytesseract.tesseract_cmd = configured_tesseract
            elif os.name == "nt" and os.path.exists(default_windows_tesseract):
                pytesseract.pytesseract.tesseract_cmd = default_windows_tesseract
            with fitz.open(stream=raw, filetype="pdf") as pdf:
                for page_number in scanned_pages:
                    page = pdf[page_number - 1]
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    image = Image.open(io.BytesIO(pix.tobytes("png")))
                    ocr_languages = os.environ.get("OCR_LANGUAGES", "eng").strip() or "eng"
                    page_texts[page_number - 1] = pytesseract.image_to_string(image, lang=ocr_languages)
                    ocr_used = True
        except (ImportError, OSError, Exception) as exc:
            # Do not fail all digital pages because OCR isn't configured.
            ocr_error = str(exc)
    return "\n\n".join(page_texts), links, {"ocr_used": ocr_used, "scanned_pages": scanned_pages, "ocr_error": ocr_error}


def _extract_docx(raw: bytes):
    try:
        document = Document(io.BytesIO(raw))
    except (zipfile.BadZipFile, PackageNotFoundError, ValueError, KeyError) as exc:
        raise ValueError("The uploaded DOCX file appears to be corrupted or invalid. Please re-save it as .docx and try again.") from exc
    lines = []
    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            lines.append(paragraph.text)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                lines.append(" | ".join(cells))

    # Contact information is often placed in Word headers/footers rather than body paragraphs.
    parts = [document.part]
    for section in document.sections:
        for part in (section.header, section.footer):
            parts.append(part.part)
            for paragraph in part.paragraphs:
                if paragraph.text.strip():
                    lines.append(paragraph.text)
            for table in part.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        lines.append(" | ".join(cells))

    links = []
    try:
        from docx.oxml.ns import qn
        seen = set()
        for part in parts:
            root = part.element.body if hasattr(part.element, "body") else part.element
            for hyperlink in root.iter(qn("w:hyperlink")):
                rid = hyperlink.get(qn("r:id"))
                label = "".join(node.text or "" for node in hyperlink.iter(qn("w:t")))
                if rid and rid in part.rels:
                    url = part.rels[rid].target_ref
                    if url not in seen:
                        links.append({"label": label or url, "url": url})
                        seen.add(url)
    except Exception:
        pass
    return "\n".join(lines), links, {"ocr_used": False, "scanned_pages": [], "ocr_error": ""}


def extract_uploaded_resume(upload, enable_ocr=True):
    filename = getattr(upload, "name", "resume")
    suffix = Path(filename).suffix.lower()
    size = getattr(upload, "size", None)
    if size is not None and size > MAX_FILE_BYTES:
        raise ValueError("The file is larger than 10 MB. Please upload a smaller resume.")
    raw = upload.read()
    if not raw:
        raise ValueError("The uploaded file is empty.")
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("The file is larger than 10 MB. Please upload a smaller resume.")
    if suffix == ".pdf":
        text, links, metadata = _extract_pdf(raw, enable_ocr=enable_ocr)
    elif suffix == ".docx":
        text, links, metadata = _extract_docx(raw)
    else:
        raise ValueError("Please upload a PDF or DOCX file.")
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if len(re.sub(r"\s", "", text)) < 25:
        if metadata.get("scanned_pages") and metadata.get("ocr_error"):
            raise ValueError("This looks like a scanned PDF, but OCR could not run. Install Tesseract OCR and pytesseract, then retry. Details: " + metadata["ocr_error"][:180])
        raise ValueError("We could not extract enough text from this file. Check that it contains selectable text or that OCR is installed for scanned PDFs.")
    return text, links, metadata
