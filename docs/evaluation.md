# Honest evaluation: 77 / 100

Scored against the original spec. Weights reflect what the spec stresses most: consent and safety,
voice quality and real-time behaviour. A point is given only for behaviour that was implemented and
tested here; "designed for" earns nothing. Evidence is in the repo (tests, `benchmarks/results/`).

| # | Area | Weight | Score | Evidence | What's missing |
|---|---|---|---|---|---|
| 1 | Consent, safety, ethics | 10 | **9** | Versioned consent, revocation cascades, own-voice and multi-speaker checks, live verification, representative gate with spoken disclosure, approval mode, takeover, emergency stop, AI-labelled audio; all tested | Verification can be passed by a live clone of the owner's own voice |
| 2 | Enrollment and preprocessing | 7 | **6** | WAV/MP3/FLAC/M4A/WebM, SNR ±3 dB, clipping, LUFS, VAD, near-duplicate, quality ranking, encrypted storage; browser recording in UI | Not tried on the owner's real voice |
| 3 | Voice analysis | 6 | **5** | F0, jitter, shimmer, HNR, formants, MFCC, spectral, rhythm validated on tones and LibriSpeech; ECAPA separates same (≥ 0.72) vs different (≤ 0.25) speakers | Formant accuracy only checked loosely |
| 4 | Cloning engines | 10 | **7** | Chatterbox Turbo and Qwen3-TTS run as workers, conditioning cache asserted, both clone in containers | ElevenLabs and custom fine-tuning not built; GPU path not run |
| 5 | Similarity evaluation and selection | 7 | **5** | 18 held-out sentences × 3 speakers: ECAPA, impostor, WER/CER, F0, rate, RTF; reasoned choice | No human ratings yet; no GPU numbers |
| 6 | Real-time STT | 7 | **5** | Streaming VAD endpointing, Groq Whisper (1.05 s p50, WER 2.4 %) and local faster-whisper (2.6 s), ordered finals, silence never billed, fallback on 429 | No Deepgram, no partial transcripts, no auto-reconnect |
| 7 | Question detection and conversation FSM | 6 | **5** | Detector, fragment merge, echo guard, barge-in < 200 ms, duplicate suppression, FSM race found by load test and fixed | Tuned on own labels (F1 1.0 is optimistic) |
| 8 | LLM gateway and cost | 8 | **7** | Small-first routing (97.5 %), exact + semantic cache, budgets, rate limit, dedup, retries, provider-reported cost; first token 1.1 s p50 | Ollama fallback never reached a live model |
| 9 | Personal RAG | 7 | **6** | PDF/DOCX/MD/TXT, versioning, pgvector + full-text + RRF + cross-encoder, recall@5 ≥ 0.8, off-topic returns nothing, sources shown | Second-person fix uses a looser threshold; small labelled set |
| 10 | Streaming voice output and latency | 8 | **4** | Sentence streaming, first audio before LLM finishes, bounded queue, cancel; measured p50/p95 | First cloned audio 9.9 s p50 on CPU: not real time; GPU not measured |
| 11 | App modes | 6 | **3** | Studio, interview practice, meeting copilot with approval, disclosed representative all work | No question generation or answer scoring for interviews, no meeting summaries/action items, offline mode unverified |
| 12 | Frontend | 6 | **5** | 15 pages on shadcn/ui; live page shows waveform, transcript, question, answer, model, latency, tokens, cost, pause/stop/takeover; 18 Playwright flows | No reconnect UI; desktop layout only checked |
| 13 | Security and privacy | 6 | **5** | Envelope encryption, Argon2, token revocation, cross-user sweep, rate limits, audit, export, deletion, retention | No KMS or key rotation; TLS left to deployment |
| 14 | Testing | 4 | **3** | 92 backend + 18 e2e tests, all passing; load test with 8 concurrent users | e2e not in CI; no mypy; load test is a custom script, not Locust |
| 15 | Deployment and docs | 2 | **2** | Compose with CPU/GPU profiles, 4 images built, CPU stack verified in containers, API/troubleshooting/limitations/security/readiness docs | — |
| | **Total** | **100** | **77** | | |

## What would move the score most
1. **GPU run (+5 to +7).** Run both benchmarks on Tirth's GPU. If Qwen3 1.7B reaches RTF < 1,
   areas 4, 5 and 10 rise.
2. **Interview and meeting extras (+2 to +3).** Generate questions from a resume and job
   description, score answers, and write meeting summaries with action items.
3. **Human listening test (+1 to +2).** Ten listeners each rate 20 clips through the comparison lab.
4. **Optional providers (+1 to +2).** Add Deepgram streaming with partial transcripts and verify
   the Ollama fallback on Tirth's PC.
5. **CI and type checks (+1).** Run e2e in CI with a provider key secret, and add mypy.
