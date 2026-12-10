import hashlib
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.voice import _owned
from app.auth.deps import current_user
from app.database.session import get_db
from app.models.entities import DocumentChunk, KnowledgeDocument, User
from app.rag.embeddings import embed_passages
from app.rag.ingestion.chunking import chunk
from app.rag.ingestion.extract import MIME, ExtractError, extract
from app.rag.retrieval.hybrid import search
from app.security.audit import audit
from app.security.crypto import unwrap_data_key
from app.storage import encrypted as store

router = APIRouter(prefix="/kb", tags=["knowledge"])
CATEGORIES = {"resume", "project", "github", "portfolio", "academic", "skills", "experience",
              "interview_notes", "meeting_agenda", "company", "faq", "other"}
MAX_DOC = 20 * 1024 * 1024


class DocOut(BaseModel):
    id: uuid.UUID
    title: str
    category: str
    version: int
    chunks: int
    status: str = "indexed"


@router.post("/documents", response_model=DocOut, status_code=201)
async def upload(file: UploadFile = File(...), category: str = Form("other"),
                 title: str | None = Form(None), user: User = Depends(current_user),
                 db: AsyncSession = Depends(get_db)) -> DocOut:
    if category not in CATEGORIES:
        raise HTTPException(400, f"category must be one of {sorted(CATEGORIES)}")
    data = await file.read(MAX_DOC + 1)
    if len(data) > MAX_DOC:
        raise HTTPException(413, "Document larger than 20 MB")
    name = file.filename or "document.txt"
    title = (title or name.rsplit(".", 1)[0])[:300]
    sha = hashlib.sha256(data).hexdigest()
    prev = (await db.scalars(select(KnowledgeDocument).where(
        KnowledgeDocument.user_id == user.id, KnowledgeDocument.title == title)
        .order_by(KnowledgeDocument.version.desc()))).first()
    if prev and prev.content_sha256 == sha:  # incremental indexing: unchanged file, no work
        n = await db.scalar(select(func.count()).where(DocumentChunk.document_id == prev.id))
        return DocOut(id=prev.id, title=prev.title, category=prev.category,
                      version=prev.version, chunks=n, status="unchanged")
    try:
        blocks = await run_in_threadpool(extract, data, name)
    except ExtractError as e:
        raise HTTPException(415, str(e)) from None
    chunks = chunk(blocks)
    if not chunks:
        raise HTTPException(422, "No text could be extracted")
    vecs = await run_in_threadpool(embed_passages, [c["text"] for c in chunks])
    key = store.put(user.id, unwrap_data_key(user.wrapped_data_key), "kb", data)
    doc = KnowledgeDocument(user_id=user.id, title=title, category=category,
                            mime_type=MIME.get(name.rsplit(".", 1)[-1].lower(), "text/plain"),
                            storage_key=key, content_sha256=sha,
                            version=(prev.version + 1) if prev else 1,
                            metadata_={"filename": name, "blocks": len(blocks)})
    db.add(doc)
    await db.flush()
    db.add_all([DocumentChunk(user_id=user.id, document_id=doc.id, ordinal=i, text=c["text"],
                              embedding=v.tolist(), metadata_={"heading": c.get("heading"),
                                                               "page": c.get("page")})
                for i, (c, v) in enumerate(zip(chunks, vecs, strict=True))])
    await db.flush()
    await db.execute(update(DocumentChunk).where(DocumentChunk.document_id == doc.id)
                     .values(tsv=func.to_tsvector(text("'english'"), DocumentChunk.text)))
    old_keys = []
    if prev:  # new version replaces the old one in the index; old file removed after commit
        old = (await db.scalars(select(KnowledgeDocument).where(
            KnowledgeDocument.user_id == user.id, KnowledgeDocument.title == title,
            KnowledgeDocument.id != doc.id))).all()
        old_keys = [o.storage_key for o in old]
        await db.execute(delete(KnowledgeDocument).where(
            KnowledgeDocument.id.in_([o.id for o in old])))
    audit(db, "kb.document_indexed", user.id, str(doc.id), {"chunks": len(chunks)})
    await db.commit()
    for k in old_keys:
        store.delete(k)
    return DocOut(id=doc.id, title=doc.title, category=doc.category, version=doc.version,
                  chunks=len(chunks))


@router.get("/documents", response_model=list[DocOut])
async def list_docs(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(KnowledgeDocument, func.count(DocumentChunk.id))
        .outerjoin(DocumentChunk, DocumentChunk.document_id == KnowledgeDocument.id)
        .where(KnowledgeDocument.user_id == user.id).group_by(KnowledgeDocument.id)
        .order_by(KnowledgeDocument.created_at))).all()
    return [DocOut(id=d.id, title=d.title, category=d.category, version=d.version, chunks=n)
            for d, n in rows]


@router.delete("/documents/{doc_id}", status_code=204)
async def delete_doc(doc_id: uuid.UUID, user: User = Depends(current_user),
                     db: AsyncSession = Depends(get_db)) -> None:
    d = await _owned(db, KnowledgeDocument, doc_id, user)
    key = d.storage_key
    await db.delete(d)  # chunks cascade
    audit(db, "kb.document_deleted", user.id, str(doc_id))
    await db.commit()
    store.delete(key)


@router.get("/search")
async def kb_search(q: str, k: int = 4, user: User = Depends(current_user),
                    db: AsyncSession = Depends(get_db)) -> list[dict]:
    hits = await search(db, user.id, q, k=min(k, 10))
    return [{"chunk_id": str(h.chunk_id), "document_id": str(h.document_id), "title": h.title,
             "category": h.category, "heading": h.heading, "page": h.page, "text": h.text,
             "cosine": round(h.cosine, 4), "score": round(h.score, 5),
             "rerank": None if h.rerank is None else round(h.rerank, 3)} for h in hits]
