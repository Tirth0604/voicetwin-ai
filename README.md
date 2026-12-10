# VoiceTwin AI

Personalized, consent-gated real-time voice agent. See [docs/architecture.md](docs/architecture.md)
for the design, verified providers and per-phase acceptance criteria.

## Status
| Phase | State |
|---|---|
| 1 Requirements, hardware, architecture | done |
| 2 Backend foundation, DB, auth | done — 13 tests pass against real Postgres 16 + pgvector and Redis 7 |
| 3 Enrollment, consent, preprocessing | done — 33 tests total; SNR measured within ±3 dB, VAD 1.5 ms/frame on CPU |
| 4 Voice analysis + ECAPA embeddings | done — 42 tests; F0 ±1 Hz on tones, jitter vs ground truth, same/different speaker separated on real LibriSpeech voices (same ≥ 0.72, different ≤ 0.25) |
| 5 Chatterbox Turbo + Qwen3-TTS | done — both run real zero-shot clones (CPU) behind worker services; clones match the owner's held-out voice by ECAPA and not other speakers; cached conditioning verified |
| 6 TTS benchmark + selection | running (see benchmarks/results) |
| 7 Real-time STT + WebSocket | done — streaming VAD endpointing, Groq Whisper turbo + local faster-whisper with fallback, in-order finals, silence never sent (real Groq verified) |
| 8 LLM gateway | done — small-first routing (97.5% on labelled set), exact+semantic cache, budget, rate limit, dedup, retry/backoff, fallback; cost from Groq-reported usage |
| 9 Personal knowledge base | done — PDF/DOCX/MD/TXT ingestion, structure-aware chunks, pgvector HNSW + Postgres full-text, RRF fusion, cross-encoder relevance filter, versioning, deletion, source attribution; recall@5 ≥ 0.8 on 30 labelled questions, off-topic questions retrieve nothing |
| 10–15 | in progress |

## Run (development)
```bash
cp .env.example .env   # fill VT_JWT_SECRET and VT_MASTER_KEY
docker compose up --build
curl localhost:8000/health
```

## Tests
```bash
cd backend && pip install -e ".[dev]" && pytest -q   # needs Postgres (db voicetwin_test) and Redis on localhost
```
