"""Exact + semantic response cache in Redis, per user. Only non-personal answers that
completed normally are stored ("validated"), with a TTL."""
import hashlib
import json
import re
from functools import lru_cache

import numpy as np

from app.core.redis import get_redis

TTL_S = 7 * 24 * 3600
MAX_ENTRIES = 500


@lru_cache
def _embedder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("BAAI/bge-small-en-v1.5", device="cpu")


def embed(texts: list[str]) -> np.ndarray:
    return np.asarray(_embedder().encode(texts, normalize_embeddings=True), dtype=np.float32)


def _norm(q: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", q.lower()).strip()


def _k(user_id, mode: str) -> str:
    return f"llmcache:{user_id}:{mode}"


async def lookup(user_id, mode: str, question: str, threshold: float) -> dict | None:
    r = get_redis()
    digest = hashlib.sha256(_norm(question).encode()).hexdigest()
    exact = await r.get(f"{_k(user_id, mode)}:x:{digest}")
    if exact:
        return json.loads(exact) | {"cache": "exact"}
    raw = await r.lrange(f"{_k(user_id, mode)}:s", 0, MAX_ENTRIES - 1)
    if not raw:
        return None
    items = [json.loads(x) for x in raw]
    q = embed([question])[0]
    sims = np.array([np.dot(q, np.array(i["v"], np.float32)) for i in items])
    best = int(sims.argmax())
    if sims[best] >= threshold:
        return {"answer": items[best]["answer"], "cache": "semantic",
                "similarity": float(sims[best]), "matched": items[best]["q"]}
    return None


async def store(user_id, mode: str, question: str, answer: str) -> None:
    r = get_redis()
    k = _k(user_id, mode)
    await r.set(f"{k}:x:{hashlib.sha256(_norm(question).encode()).hexdigest()}",
                json.dumps({"answer": answer}), ex=TTL_S)
    v = embed([question])[0]
    await r.lpush(f"{k}:s", json.dumps({"q": question, "answer": answer,
                                       "v": [round(float(x), 5) for x in v]}))
    await r.ltrim(f"{k}:s", 0, MAX_ENTRIES - 1)
    await r.expire(f"{k}:s", TTL_S)
