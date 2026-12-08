"""Secure temporary file handling and text extraction for PDF, DOCX, DOC, and text."""

import logging
from pathlib import Path
import re
import tempfile
from typing import Any

from docx import Document
from pypdf import PdfReader
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from app.utils.validators import ValidationError

logger = logging.getLogger(__name__)

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024  # 10 MB limit
ALLOWED_DOC_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt"}
ALLOWED_DOC_MIMES = {
    "application/pdf",
    "application/x-pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "text/plain",
    "application/octet-stream",  # some browsers send generic octet-stream for .docx/.doc
    "",
}

_OLE_DOC_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"


def _clean_extracted_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    collapsed = "\n".join(ln for ln in lines if ln)
    return collapsed.strip()


def extract_text_from_pdf(file_path: Path) -> dict[str, Any]:
    """Extract text from multi-page PDFs and detect scanned/image-only PDFs."""
    header = file_path.read_bytes()[:8]
    if not header.startswith(b"%PDF-"):
        raise ValidationError(
            "The uploaded file does not appear to be a valid PDF document."
        )

    try:
        reader = PdfReader(str(file_path))
        if reader.is_encrypted:
            raise ValidationError(
                "Password-protected or encrypted PDFs are not supported. Please unlock the PDF and re-upload."
            )
        page_texts: list[str] = []
        image_count = 0
        for page in reader.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                page_texts.append(txt)
            try:
                image_count += len(page.images)
            except Exception as exc:
                logger.debug("Unable to count embedded PDF images: %s", type(exc).__name__)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(
            f"Unable to read PDF document (corrupted or unsupported PDF structure: {type(exc).__name__})."
        ) from exc

    page_count = len(reader.pages)
    combined = _clean_extracted_text("\n".join(page_texts))
    alpha_chars = len(re.findall(r"[A-Za-z0-9]", combined))

    if page_count == 0 or alpha_chars < 30:
        raise ValidationError(
            f"Scanned or image-only PDF detected ({page_count} page(s), {image_count} embedded image(s), "
            "no selectable text found). OCR is required before extraction. Please run OCR, convert to DOCX/text-based PDF, or paste text directly.",
            details={"ocr_required": True, "page_count": page_count},
        )

    return {
        "text": combined,
        "page_count": page_count,
        "file_type": "pdf",
        "ocr_required": False,
    }


def extract_text_from_docx(file_path: Path) -> dict[str, Any]:
    """Extract paragraphs and table contents from a DOCX document."""
    header = file_path.read_bytes()[:4]
    if header != _ZIP_MAGIC:
        raise ValidationError(
            "The uploaded .docx file is not a valid Word OOXML document."
        )

    try:
        doc = Document(str(file_path))
        chunks: list[str] = []

        for section in doc.sections:
            for hdr_para in section.header.paragraphs:
                if hdr_para.text.strip():
                    chunks.append(hdr_para.text.strip())

        for para in doc.paragraphs:
            if para.text.strip():
                chunks.append(para.text.strip())

        for table in doc.tables:
            for row in table.rows:
                row_cells = [
                    re.sub(r"\s+", " ", cell.text).strip()
                    for cell in row.cells
                    if cell.text and cell.text.strip()
                ]
                # Deduplicate merged adjacent cells while preserving order
                unique_cells = list(dict.fromkeys(row_cells))
                if unique_cells:
                    chunks.append(" | ".join(unique_cells))
    except Exception as exc:
        raise ValidationError(
            f"Unable to parse DOCX document (corrupted or invalid file: {type(exc).__name__})."
        ) from exc

    combined = _clean_extracted_text("\n".join(chunks))
    if len(re.findall(r"[A-Za-z0-9]", combined)) < 15:
        raise ValidationError(
            "The uploaded DOCX document contains no readable text content."
        )

    return {
        "text": combined,
        "page_count": None,
        "file_type": "docx",
        "ocr_required": False,
    }


def extract_text_from_doc(file_path: Path) -> dict[str, Any]:
    """Inspect .doc uploads: reject legacy OLE binary .doc clearly; parse if DOCX/plain text."""
    raw = file_path.read_bytes()
    if raw.startswith(_OLE_DOC_MAGIC):
        raise ValidationError(
            "Legacy binary .doc (Word 97-2003) files cannot be reliably parsed on this server "
            "without LibreOffice or Microsoft Word. Please save/export the file as .docx or .pdf and re-upload.",
            details={"unsupported_legacy_doc": True},
        )
    if raw.startswith(_ZIP_MAGIC):
        return extract_text_from_docx(file_path)
    # Some tools save plain text / UTF-8 text with .doc extension
    try:
        decoded = _clean_extracted_text(raw.decode("utf-8"))
        if len(re.findall(r"[A-Za-z0-9]", decoded)) >= 15 and not decoded.startswith("{\\rtf"):
            return {
                "text": decoded,
                "page_count": None,
                "file_type": "doc_text",
                "ocr_required": False,
            }
    except UnicodeDecodeError:
        pass
    raise ValidationError(
        "Unsupported or corrupted .doc format. Please convert the document to .docx or .pdf and re-upload.",
        details={"unsupported_legacy_doc": True},
    )


def extract_text_from_upload(file_storage: FileStorage) -> dict[str, Any]:
    """Validate an uploaded document, extract text inside a secure temp dir, and delete it."""
    if not file_storage or not file_storage.filename:
        raise ValidationError("No file was provided for upload.")

    safe_name = secure_filename(file_storage.filename)
    if not safe_name:
        raise ValidationError("Invalid filename.")

    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_DOC_EXTENSIONS:
        raise ValidationError(
            f"Unsupported document extension '{ext}'. Allowed formats: PDF, DOCX, DOC, TXT."
        )

    mime = (file_storage.mimetype or "").lower().split(";")[0].strip()
    if mime not in ALLOWED_DOC_MIMES:
        raise ValidationError(
            f"Unsupported MIME type '{mime}'. Please upload a valid PDF, DOCX, DOC, or TXT file."
        )

    # Read bounded bytes to enforce size limit before touching disk
    payload = file_storage.stream.read(MAX_DOCUMENT_BYTES + 1)
    if len(payload) == 0:
        raise ValidationError("Uploaded file is empty.")
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise ValidationError(
            f"Uploaded file exceeds maximum allowed size of {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB."
        )

    # TemporaryDirectory automatically deletes the file on exit
    with tempfile.TemporaryDirectory(prefix="fdp_doc_") as tmp_dir:
        tmp_path = Path(tmp_dir) / safe_name
        tmp_path.write_bytes(payload)

        if ext == ".pdf":
            result = extract_text_from_pdf(tmp_path)
        elif ext == ".docx":
            result = extract_text_from_docx(tmp_path)
        elif ext == ".doc":
            result = extract_text_from_doc(tmp_path)
        else:
            try:
                text = _clean_extracted_text(payload.decode("utf-8"))
            except UnicodeDecodeError:
                text = _clean_extracted_text(payload.decode("latin-1", errors="ignore"))
            if len(re.findall(r"[A-Za-z0-9]", text)) < 15:
                raise ValidationError("Uploaded text file contains insufficient readable text.")
            result = {
                "text": text,
                "page_count": None,
                "file_type": "txt",
                "ocr_required": False,
            }

        result["filename"] = safe_name
        return result
