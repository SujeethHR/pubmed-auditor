"""Extract text from an uploaded PDF manuscript."""

import pymupdf


def extract_text(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        if document.needs_pass:
            raise ValueError("This PDF is password protected. Upload an unlocked copy.")
        text = "\n\n".join(page.get_text() for page in document).strip()
    if not text:
        raise ValueError("This PDF has no text layer. Run OCR on it, then upload it again.")
    return text
