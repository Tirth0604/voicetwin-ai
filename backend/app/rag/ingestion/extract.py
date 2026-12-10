"""Text extraction for PDF, DOCX, Markdown and plain text, with page/heading metadata."""
import io
import re

MIME = {"pdf": "application/pdf", "docx":
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "md": "text/markdown", "txt": "text/plain"}


class ExtractError(ValueError):
    pass


def extract(data: bytes, filename: str) -> list[dict]:
    """Returns blocks: {"text", "page", "heading"}."""
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
        except Exception as e:  # noqa: BLE001 - pypdf raises many types on bad input
            raise ExtractError("Unreadable PDF") from e
        return [{"text": p.extract_text() or "", "page": i + 1, "heading": None}
                for i, p in enumerate(reader.pages)]
    if ext == "docx":
        import docx
        try:
            d = docx.Document(io.BytesIO(data))
        except Exception as e:  # noqa: BLE001
            raise ExtractError("Unreadable DOCX") from e
        blocks, heading = [], None
        for p in d.paragraphs:
            if p.style.name.lower().startswith("heading"):
                heading = p.text.strip()
            if p.text.strip():
                blocks.append({"text": p.text, "page": None, "heading": heading})
        return blocks
    if ext in ("md", "txt"):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ExtractError("Text files must be UTF-8") from e
        blocks, heading = [], None
        for para in re.split(r"\n\s*\n", text):
            m = re.match(r"^#{1,6}\s+(.*)", para.strip())
            if m:
                heading = m.group(1).strip()
            blocks.append({"text": para, "page": None, "heading": heading})
        return blocks
    raise ExtractError(f"Unsupported file type: .{ext}")
