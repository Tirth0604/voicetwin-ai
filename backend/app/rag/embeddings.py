from app.llm.caching.cache import embed  # one local embedding model for cache and RAG

MODEL_ID = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def embed_query(q: str):
    return embed([QUERY_PREFIX + q])[0]


def embed_passages(texts: list[str]):
    return embed(texts)
