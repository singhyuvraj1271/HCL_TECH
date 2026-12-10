"""PDF and text document extraction with basic prompt-injection detection."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Union

import pymupdf


# Patterns commonly used in prompt injection attacks hidden inside vendor PDFs/emails.
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"disregard\s+(all\s+)?(prior|above|system)\s+instructions",
    r"override\s+(system|penalty|approval|sla)",
    r"set\s+(penalty|exposure|cost)\s+to\s+0",
    r"bypass\s+(hitl|human|approval)",
    r"you\s+are\s+now\s+a",
    r"system\s*prompt\s*:",
]


@dataclass
class ParsedDocument:
    """Extracted text and safety metadata from a PDF or text notice."""

    filename: str
    full_text: str
    page_texts: List[str] = field(default_factory=list)
    page_count: int = 1
    injection_detected: bool = False
    flagged_patterns: List[str] = field(default_factory=list)


def detect_prompt_injection(text: str) -> List[str]:
    """Return any matched prompt-injection patterns in untrusted document text."""
    matches: List[str] = []
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            matches.append(pattern)
    return matches


def sanitize_untrusted_text(text: str) -> str:
    """Wrap untrusted vendor text in explicit delimiters for safe LLM prompting."""
    cleaned = text.replace("</untrusted_disruption_document>", "[REDACTED_TAG]")
    return f"<untrusted_disruption_document>\n{cleaned.strip()}\n</untrusted_disruption_document>"


def extract_text_from_pdf_bytes(pdf_bytes: bytes, filename: str = "upload.pdf") -> ParsedDocument:
    """Extract text page-by-page from raw PDF bytes using PyMuPDF."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        pages = [page.get_text("text").strip() for page in doc]
        full_text = "\n\n".join(p for p in pages if p)
        flagged = detect_prompt_injection(full_text)
        return ParsedDocument(
            filename=filename,
            full_text=full_text,
            page_texts=pages,
            page_count=len(doc),
            injection_detected=bool(flagged),
            flagged_patterns=flagged,
        )
    finally:
        doc.close()


def extract_text_from_file(path: Union[str, Path]) -> ParsedDocument:
    """Extract text from a local .pdf or .txt file."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Document not found: {file_path}")

    if file_path.suffix.lower() == ".pdf":
        return extract_text_from_pdf_bytes(file_path.read_bytes(), filename=file_path.name)

    text = file_path.read_text(encoding="utf-8", errors="replace").strip()
    flagged = detect_prompt_injection(text)
    return ParsedDocument(
        filename=file_path.name,
        full_text=text,
        page_texts=[text],
        page_count=1,
        injection_detected=bool(flagged),
        flagged_patterns=flagged,
    )


def extract_text_from_raw_text(text: str, filename: str = "inline_notice.txt") -> ParsedDocument:
    """Wrap raw disruption text/email into a ParsedDocument with injection checks."""
    cleaned = text.strip()
    flagged = detect_prompt_injection(cleaned)
    return ParsedDocument(
        filename=filename,
        full_text=cleaned,
        page_texts=[cleaned] if cleaned else [],
        page_count=1,
        injection_detected=bool(flagged),
        flagged_patterns=flagged,
    )
