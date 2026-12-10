"""Structure-aware chunking: keep headings with their content, split on sentence boundaries,
target ~120-220 words with one sentence of overlap so facts aren't cut in half."""
import re

SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def chunk(blocks: list[dict], target_words: int = 180, max_words: int = 260) -> list[dict]:
    chunks: list[dict] = []
    cur: list[str] = []
    meta: dict = {}

    def flush(keep_overlap: bool):
        nonlocal cur
        if cur:
            text = " ".join(cur).strip()
            if text:
                chunks.append({"text": text, **meta})
            cur = cur[-1:] if keep_overlap and len(cur) > 1 else []

    for b in blocks:
        text = re.sub(r"[ \t]+", " ", b["text"]).strip()
        if not text:
            continue
        if b.get("heading") != meta.get("heading") and cur:
            flush(False)
        meta = {"heading": b.get("heading"), "page": b.get("page")}
        prefix = f"{b['heading']}: " if b.get("heading") and not cur else ""
        for s in SENT.split(text.replace("\n", " ")):
            if prefix:
                s, prefix = prefix + s, ""
            cur.append(s)
            n = sum(len(x.split()) for x in cur)
            if n >= target_words or n >= max_words:
                flush(True)
    flush(False)
    return chunks
