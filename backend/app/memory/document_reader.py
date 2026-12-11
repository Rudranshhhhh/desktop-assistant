import json
from pathlib import Path


SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".md", ".json", ".py", ".js"}


def extract_text(path: str, max_characters: int = 120_000, max_bytes: int = 10_000_000) -> str:
    file_path = Path(path).expanduser().resolve()
    if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported document type: {file_path.suffix}")
    if not file_path.is_file():
        raise FileNotFoundError(str(file_path))
    if file_path.stat().st_size > max_bytes:
        raise ValueError(f"Document exceeds the {max_bytes // 1_000_000} MB limit.")
    if file_path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("Install pypdf to read PDF documents.") from exc
        try:
            text = "\n".join(page.extract_text() or "" for page in PdfReader(file_path).pages)
        except Exception as exc:
            raise ValueError("PDF could not be read. It may be malformed or scanned.") from exc
    else:
        text = file_path.read_text(encoding="utf-8", errors="replace")
        if file_path.suffix.lower() == ".json":
            text = json.dumps(json.loads(text), indent=2)
    if not text.strip():
        raise ValueError("Document contains no extractable text. Scanned PDFs require OCR.")
    return text[:max_characters]


def ensure_approved_path(path: str, approved_directories: str) -> Path:
    candidate = Path(path).expanduser().resolve()
    approved = [
        Path(item).expanduser().resolve()
        for item in approved_directories.split(";")
        if item.strip()
    ]
    if not approved or not any(
        candidate == root or root in candidate.parents for root in approved
    ):
        raise ValueError("Document path is not in the approved directories list.")
    return candidate


def chunks(text: str, size: int = 12_000) -> list[str]:
    return [text[index:index + size] for index in range(0, len(text), size)] or [""]
