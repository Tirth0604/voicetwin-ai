# VoiceTwin AI — Phase 1: Requirements, Environment, Dependencies, Architecture

Status: draft for review · 2026-12-10

## 1. Environment detected

| Machine | OS | CPU / RAM | GPU | Notes |
|---|---|---|---|---|
| Build container (cloud) | Ubuntu 24.04, x86_64 | 4 vCPU / 15 GB | **none** | Python 3.13, Node 22, Docker 29, FFmpeg 6.1, PostgreSQL 16, Redis 7. Files here are ephemeral; code must be pushed to GitHub. |
| Owner's computer ("tirth") | Windows x64 | not yet measured | **not yet measured** | Has Ollama installed (`~/.ollama`) and Anaconda. GPU/VRAM must be measured before choosing the local TTS model. |

Consequence: in the container only **CPU paths** can be verified end-to-end (Faster-Whisper small/base int8, Chatterbox Nano on CPU, SpeechBrain ECAPA, Librosa/Parselmouth, Groq cloud APIs if a key is provided). Chatterbox Turbo and Qwen3-TTS need a CUDA GPU for interactive latency; those benchmarks will be run on the owner's machine (or a rented GPU) and reported separately. Nothing GPU-dependent will be marked verified until it has run on a GPU.

## 2. Dependency verification (official sources, checked 2026-12-10)

### LLM — Groq (console.groq.com/docs/models)
| Model ID | Input $/1M | Output $/1M | Speed | Role |
|---|---|---|---|---|
| `openai/gpt-oss-20b` | 0.17 | 0.36 | ~1000 tok/s | default router target |
| `openai/gpt-oss-120b` | 0.33 | 0.71 | ~500 tok/s | complex / technical |
| Ollama local (e.g. qwen3 / llama 3.x quantized) | compute only | | hardware-bound | offline mode |

Groq exposes an OpenAI-compatible endpoint, so one OpenAI-compatible adapter covers Groq, Ollama (`/v1`) and other compatible vendors. Prompt-caching discount for gpt-oss: **unverified** (to check on the Groq prompt caching page before relying on it in cost estimates).

### STT
| Provider | Model | Price | Streaming |
|---|---|---|---|
| Groq | `whisper-large-v3-turbo` | $0.04 / audio hour | No — VAD-segmented utterance uploads |
| Groq | `whisper-large-v3` | $0.111 / audio hour | No |
| Deepgram | Flux (English) | $0.0065 / min | Native, with end-of-turn detection |
| Deepgram | Nova-3 monolingual streaming | $0.0048 / min (promo) | Native |
| Local | Faster-Whisper (CTranslate2) | compute only | Segmented / incremental |

Groq minimum billed length per request: **unverified**; matters for many short segments, will be measured.

### TTS / cloning
| Provider | Package / API | Languages | Notes |
|---|---|---|---|
| **Chatterbox Turbo** (350M) | `pip install chatterbox-tts`; `from chatterbox.tts_turbo import ChatterboxTurboTTS`; `model.generate(text, audio_prompt_path=...)` | English only | **Retired by Resemble AI in Aug 2026: MIT-licensed, no further maintenance.** Every output carries the Perth watermark (good for provenance). Nano variant (110M) runs on CPU. |
| Chatterbox Multilingual V3 | `ChatterboxMultilingualTTS.from_pretrained(t3_model="v3")` | 23 incl. **Hindi**; no Gujarati | Same retirement caveat. |
| **Qwen3-TTS** Base 0.6B / 1.7B | `pip install -U qwen-tts`; `Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-Base")`; `create_voice_clone_prompt(ref_audio, ref_text)` → reusable; `generate_voice_clone(text, language, voice_clone_prompt=...)` | 10 (zh, en, ja, ko, de, fr, ru, pt, es, it). **No Hindi, no Gujarati** | Base models marked streaming-capable; FlashAttention 2 recommended (bf16/fp16 GPU). |
| ElevenLabs (optional) | REST/WebSocket; Flash/Turbo tier $0.04 / 1K chars | 32 | Exact model ID and instant-clone API terms to be re-checked when a key is supplied. |

**Language finding:** no local candidate supports Gujarati. Hindi is only in Chatterbox Multilingual V3. English is the only language all candidates share, so the head-to-head benchmark is English; Hindi gets a Chatterbox-MTL-vs-ElevenLabs comparison; Gujarati is cloud-only (ElevenLabs, if supported there) or documented as unsupported.

### Analysis / audio
Librosa, praat-parselmouth, SpeechBrain `speechbrain/spkrec-ecapa-voxceleb`, Silero VAD, faster-whisper, pyloudnorm, noisereduce, FFmpeg. Versions will be pinned in `backend/pyproject.toml` (+ lock file) in Phase 2 after install tests. Python 3.11 is the target runtime because Chatterbox is tested on 3.11 and Qwen-TTS recommends 3.12; TTS engines run in separate worker images so their torch/transformers pins don't collide.

## 3. Cost model (cloud API, 30-min session, local TTS)
Assumptions: 10 min of actual speech after VAD, 30 answered questions, ~1,500 prompt tokens and ~180 output tokens each, 80% routed to 20B.

- STT Groq turbo: 10/60 h × $0.04 = **$0.0067**
- LLM: 20B 24 q × (1500×0.17 + 180×0.36)/1M = $0.0077; 120B 6 q × (1500×0.33 + 180×0.71)/1M = $0.0037 → **$0.0114**
- TTS local: $0 API (GPU compute tracked separately)
- **Estimate ≈ $0.018**, under the $0.05 target. With Deepgram Flux streaming of the full 30 min instead: +$0.195, which breaks the target, so Deepgram is opt-in only. Actual usage will be measured and reported; this is an estimate.

## 4. Architecture

```
Browser (Next.js) ──REST──▶ FastAPI API ──▶ Postgres (+pgvector)
   │  mic PCM16 frames        │              Redis (session state, cache, rate limits)
   └──WebSocket (wss)──▶ Session Orchestrator (asyncio, per-session task group)
                           │  events on an in-process bus, mirrored to Redis streams
     ┌──────────┬──────────┼──────────────┬────────────────┐
     VAD      STT gateway  Turn/Question   LLM gateway      TTS gateway ──▶ TTS worker(s)
   (Silero)  (Groq|FW|DG)  detector+FSM   (router, cache,   (sentence      (Chatterbox |
                                           budget, fallback) segmenter,     Qwen3 | 11Labs)
                                           ▲                 normalizer)     GPU process,
                                           RAG (hybrid BM25+vector)          gRPC/HTTP
```

Key decisions
1. **One FastAPI app + separate TTS worker processes.** TTS models are large and have conflicting deps; they run as their own services behind a `TTSProvider` HTTP contract, warmed up at start, with cached speaker conditioning per voice-profile version.
2. **Provider contracts** (`typing.Protocol` + Pydantic): `STTProvider.transcribe_segment / stream`, `LLMProvider.stream_chat`, `TTSProvider.synthesize_stream`, `EmbeddingProvider.embed`. Each adapter declares capabilities (streaming, languages, price) so the router can choose honestly.
3. **Conversation state machine**: IDLE → LISTENING → TRANSCRIBING → QUESTION_READY → GENERATING → SPEAKING → LISTENING, plus PAUSED, CANCELLED, ERROR. Barge-in: VAD speech during SPEAKING cancels the TTS/LLM tasks (asyncio cancellation) and sends `playback.stop`. Self-echo guard: browser echoCancellation + server ignores input while its own audio plays unless energy and speaker embedding differ from the owner's synthetic voice.
4. **pgvector over ChromaDB**: one database, transactional deletes (GDPR-style erasure is one SQL transaction), BM25 via Postgres full-text search, fused with reciprocal rank fusion.
5. **Streaming TTS**: token stream → sentence/clause segmenter (min 1 clause, max ~25 words) → normalizer (numbers, dates, acronyms, pronunciation dictionary) → bounded asyncio queue (backpressure, max 3 pending segments) → TTS → Opus/PCM chunks over WebSocket → AudioWorklet gapless player.
6. **Security**: Argon2 password hashing, short-lived JWT + refresh rotation, RBAC (owner/admin), per-user AES-GCM envelope encryption for audio and embeddings (key per user, master key from env/KMS), audit log table, global emergency stop endpoint that cancels every task for the user.
7. **Consent and safeguards (hard requirements):** a voice profile can only be created after a signed consent record and an owner-verification step (owner reads a randomly generated phrase, which is transcribed and matched, and its speaker embedding must match the enrollment samples). Cloning anyone else requires an uploaded, owner-attested permission record. Mode 4 always plays/shows an AI disclosure at session start; commitments and sensitive actions require human approval; exported audio is labelled synthetic and watermarked where the engine supports it (Chatterbox Perth).

## 5. Phase plan with acceptance criteria
Each phase ends with its automated tests passing in CI.

| # | Phase | Acceptance criteria (measurable) |
|---|---|---|
| 2 | Repo, backend foundation, DB | `docker compose up` brings up api, postgres, redis; Alembic migration creates all 15 entities; `/health` 200; auth register/login/refresh tests pass; pytest + ruff + mypy green in CI. |
| 3 | Enrollment + preprocessing | Upload WAV/MP3/FLAC/M4A and browser recording; per-sample SNR, clipping %, LUFS, speech ratio, duplicate (embedding cosine > 0.98) reported; bad samples rejected with a reason; consent required (API returns 403 without it); originals and processed stored encrypted; tests on synthetic fixtures with known SNR/clipping. |
| 4 | Analysis + embeddings | F0 stats, formants F1–F3, jitter, shimmer, HNR, MFCC, spectral features, WPM, pause stats computed and validated against reference values on synthetic tones and a public speech clip (within stated tolerance); ECAPA embedding stored encrypted, versioned profile. |
| 5 | Chatterbox + Qwen3 | Both adapters synthesize from a stored profile; speaker conditioning cached (second call skips re-encoding, asserted); cold/warm start times recorded; runs on GPU, Nano CPU fallback verified in CI. |
| 6 | Benchmark + selection | Same held-out set for each engine: ECAPA cosine, F0 distribution distance, speaking-rate deviation, WER/CER via Whisper, RTF, TTFA; human rating form (MOS-style) in UI; results saved and shown; choice recorded with rationale. |
| 7 | Real-time STT + transport | WebSocket audio with reconnect; Silero VAD < 50 ms per 32 ms frame on CPU (measured); partial/final transcripts; silence never sent to paid STT (asserted by counting uploaded seconds vs speech seconds). |
| 8 | LLM gateway + cost | Streaming from Groq and Ollama; router picks 20B for simple, 120B for complex on a labelled 50-question set (≥ 85% agreement); semantic cache hit test; budget limit cancels requests; token and $ accounting matches provider usage fields exactly. |
| 9 | RAG | Ingest PDF/DOCX/MD/TXT; hybrid retrieval recall@5 ≥ 0.8 on a 30-question labelled set from a sample resume; delete removes chunks; answers cite sources; "unknown" returned when not in KB (hallucination test). |
| 10 | Orchestration + question detection | FSM transition tests incl. barge-in, pause, cancel, error; question classifier F1 ≥ 0.9 on a labelled set; no duplicate responses; no response to own audio in loopback test. |
| 11 | Streaming voice out | First audio before LLM completes (asserted by timestamps); cancellation stops playback < 200 ms; queue bounded; no repeated words (WER of synthesized vs text). |
| 12 | Frontend | All listed pages; Playwright clicks every interactive control and asserts an effect; live agent page shows waveform, transcript, question, answer, model, latency, tokens, cost, pause/stop/takeover. |
| 13 | Security/privacy | Cross-user access tests (403 on every resource), rate limits, encrypted-at-rest check (raw bytes not WAV), export and full deletion tests, emergency stop test, consent gating tests. |
| 14 | Testing + optimization | Full pytest + Playwright report; load test (locust) N concurrent sessions; latency p50/p95 end-of-question → first audio reported for CPU and GPU separately. |
| 15 | Docker + docs | Compose with CPU and GPU profiles; README, API docs (OpenAPI), troubleshooting, limitations, production-readiness assessment, honest 100-point evaluation. |

## 6. Known risks / blockers
- **No GPU in the build container.** GPU numbers need the owner's machine or a rented GPU.
- **Chatterbox is unmaintained** since Aug 2026; keep it behind the adapter, pin versions, prefer Qwen3-TTS if benchmarks are close.
- **Gujarati is unsupported locally**, Hindi only via Chatterbox Multilingual.
- **API keys needed** for verification: Groq (required for the main cloud path), Deepgram and ElevenLabs (optional). Without them only local paths are verified.
- **Real voice data** from the owner is needed for Phases 4–6; until then tests use public-domain speech and synthetic signals.
