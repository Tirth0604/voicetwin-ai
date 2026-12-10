"""Hybrid retrieval: pgvector cosine + Postgres full-text (BM25-style ts_rank_cd), fused with
reciprocal rank fusion, then filtered for relevance so unrelated context never reaches the
prompt. Always scoped to one user."""
import uuid
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.routing.router import PERSONAL_PAT
from app.rag.embeddings import embed_query

RRF_K = 60
# calibrated on benchmarks/datasets/rag_labels.json vs. off-topic questions; see test_phase9
RERANK_MIN = -8.0
COSINE_STRONG = 0.6
# questions about the owner ("where did you work") are phrased in second person while the
# documents are third person, so the cross-encoder scores them low; trust a moderate cosine instead
COSINE_PERSONAL = 0.5


@lru_cache
def _reranker():
    from sentence_transformers import CrossEncoder
    return CrossEncoder("cross-encoder/ms-marco-MiniLM-L6-v2", device="cpu")


@dataclass
class Hit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    category: str
    text: str
    heading: str | None
    page: int | None
    cosine: float
    fts_rank: float | None
    score: float
    rerank: float | None = None


async def search(db: AsyncSession, user_id: uuid.UUID, query: str, k: int = 4,
                 candidates: int = 20, categories: list[str] | None = None,
                 rerank: bool = True) -> list[Hit]:
    qv = embed_query(query)
    vec = "[" + ",".join(f"{x:.6f}" for x in qv) + "]"
    cat_sql = "AND d.category = ANY(:cats)" if categories else ""
    params = {"uid": user_id, "v": vec, "q": query, "n": candidates, "cats": categories}
    vrows = (await db.execute(text(f"""
        SELECT c.id, 1 - (c.embedding <=> CAST(:v AS vector)) AS cos
        FROM document_chunks c JOIN knowledge_documents d ON d.id = c.document_id
        WHERE c.user_id = :uid {cat_sql}
        ORDER BY c.embedding <=> CAST(:v AS vector) LIMIT :n"""), params)).all()
    frows = (await db.execute(text(f"""
        SELECT c.id, ts_rank_cd(c.tsv, q) AS r
        FROM document_chunks c JOIN knowledge_documents d ON d.id = c.document_id,
             websearch_to_tsquery('english', :q) q0,
             to_tsquery('english', replace(replace(replace(CAST(q0 AS text), ' & ', ' | '),
                                                   '!', ''), '<->', '|')) q
        WHERE c.user_id = :uid AND c.tsv @@ q {cat_sql}
        ORDER BY r DESC LIMIT :n"""), params)).all() if query.strip() else []
    fused: dict[uuid.UUID, float] = {}
    for rank, (cid, _) in enumerate(vrows):
        fused[cid] = fused.get(cid, 0) + 1 / (RRF_K + rank + 1)
    for rank, (cid, _) in enumerate(frows):
        fused[cid] = fused.get(cid, 0) + 1 / (RRF_K + rank + 1)
    cos = {cid: float(c) for cid, c in vrows}
    fts = {cid: float(r) for cid, r in frows}
    ids = sorted(fused, key=lambda c: fused[c], reverse=True)[:candidates]
    if not ids:
        return []
    rows = (await db.execute(text("""
        SELECT c.id, c.document_id, d.title, d.category, c.text, c.metadata
        FROM document_chunks c JOIN knowledge_documents d ON d.id = c.document_id
        WHERE c.id = ANY(:ids) AND c.user_id = :uid"""), {"ids": ids, "uid": user_id})).all()
    by = {r[0]: r for r in rows}
    scores = {}
    if rerank:
        import asyncio
        preds = await asyncio.to_thread(_reranker().predict, [(query, by[c][4]) for c in ids])
        scores = {c: float(p) for c, p in zip(ids, preds, strict=True)}
        # relevance filter: reranker agrees, or a strong semantic match
        min_cos = COSINE_PERSONAL if PERSONAL_PAT.search(query) else COSINE_STRONG
        ids = [c for c in ids if scores[c] >= RERANK_MIN or cos.get(c, 0) >= min_cos]
        ids.sort(key=lambda c: (scores[c] >= RERANK_MIN, cos.get(c, 0) if scores[c] < RERANK_MIN
                                else scores[c]), reverse=True)
    out = []
    for cid in ids[:k]:
        r = by[cid]
        m = r[5] or {}
        out.append(Hit(cid, r[1], r[2], r[3], r[4], m.get("heading"), m.get("page"),
                       cos.get(cid, 0.0), fts.get(cid), fused[cid], scores.get(cid)))
    return out
