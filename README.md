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
| 6 TTS benchmark + selection | done — 18 held-out sentences × 3 real speakers on CPU: Qwen3 ECAPA 0.717 / WER 5.1% / RTF 7.7, Chatterbox 0.659 / 5.2% / RTF 3.0. Qwen3 default, Chatterbox for live turns on CPU ([decision](docs/tts-selection.md)). No GPU numbers, no human ratings yet |
| 7 Real-time STT + WebSocket | done — streaming VAD endpointing, Groq Whisper turbo + local faster-whisper with fallback, in-order finals, silence never sent (real Groq verified) |
| 8 LLM gateway | done — small-first routing (97.5% on labelled set), exact+semantic cache, budget, rate limit, dedup, retry/backoff, fallback; cost from Groq-reported usage |
| 9 Personal knowledge base | done — PDF/DOCX/MD/TXT ingestion, structure-aware chunks, pgvector HNSW + Postgres full-text, RRF fusion, cross-encoder relevance filter, versioning, deletion, source attribution; recall@5 ≥ 0.8 on 30 labelled questions, off-topic questions retrieve nothing |
| 10 Question detection + conversation FSM | done — question F1 on 50 labelled utterances, incomplete-fragment merge, echo guard, barge-in, approval mode, duplicate suppression. Rules tuned on own labels (overfitting risk) |
| 11 Streaming TTS pipeline | done — sentence segmentation, text normalization, bounded queue, ordered chunks, cancel |
| 12 Frontend | done — Next.js + shadcn/ui, 15 pages (dashboard, enrollment, analysis, studio, comparison lab, live agent, mock interview, meeting copilot, knowledge base, history, benchmarks, costs, settings, privacy, login). 18 Playwright flows click every control against the real stack (real Groq, real cloning) |
| 13 Security + privacy | done — owner verification (liveness phrase + ECAPA), representative-mode gate, emergency stop, export, full deletion, retention job, cross-user access sweep, synthetic-audio labelling |
| 14 Testing, load, latency | done — 92 backend tests + 18 Playwright flows pass. CPU latency in [LATENCY.md](benchmarks/results/LATENCY.md): first LLM token p50 1.1 s, Groq STT 1.1 s, cloned-voice first audio p50 9.9 s on CPU (GPU not measured). Load: 8 concurrent users, 23/24 answered; the miss was Groq free-tier tokens-per-minute |
| 15 Docker + docs | done — compose with CPU/GPU profiles (4 images built, CPU stack verified in containers), [API](docs/api.md), [troubleshooting](docs/troubleshooting.md), [limitations](docs/limitations.md), [security](docs/security-privacy.md), [production readiness](docs/production-readiness.md) |
| 16 Practice + live meetings | done — practice mode (agent asks as interviewer or colleague, hears your spoken answer, coaches it, speaks a model answer in your cloned voice); meeting answers always open with a spoken AI disclosure that can't be skipped; answers copy your own wording habits learned from your transcribed speech; meeting tab audio as input. Real run: [practice_meeting_e2e.py](benchmarks/practice_meeting_e2e.py) |

**Honest score: [77 / 100](docs/evaluation.md).** Biggest gaps: live cloned voice is not real time on CPU (first audio p50 9.9 s), GPU unmeasured, no human ratings, no meeting summaries or action items.

## Run
```bash
./scripts/start.sh          # Linux/macOS
.\scripts\start.ps1         # Windows PowerShell
```
One command starts everything on CPU: API :8000, web :3000, voice cloning (Chatterbox), a local
LLM (Ollama, qwen2.5:1.5b) and local Whisper. No GPU and no API key are needed. The script writes
`.env` with random secrets on first run; add `GROQ_API_KEY` there for faster answers (Groq is
used first when a key is set, the local model otherwise). First start downloads about 3 GB of models.

Needs about 6 GB of RAM for Docker. On Windows, Docker Desktop gets half your RAM by default:
put `[wsl2]` and `memory=6GB` in `%UserProfile%\.wslconfig`, then run `wsl --shutdown`.
Optional: `docker compose --profile qwen3 up -d` adds Qwen3-TTS (better similarity, ~8 GB more RAM).
Open http://localhost:3000, create an account, give consent and record on the Enrollment page.

## Tests
```bash
cd backend && pip install -e ".[dev]" && pytest -q   # needs Postgres (db voicetwin_test) and Redis on localhost
cd frontend && npx playwright test --trace off      # needs the full stack running (see frontend/README.md)
python benchmarks/latency_load.py                   # latency + load against a running API
```
