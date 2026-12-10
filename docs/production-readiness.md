# Production readiness

**Verdict: ready for a supervised single-user pilot (the owner, on their own machine or one server),
not ready for public multi-tenant launch.**

## Ready
| Area | Evidence |
|---|---|
| Correctness | 92 backend tests against real Postgres+pgvector, Redis, real Groq, real cloning workers; 18 Playwright flows clicking every control. |
| Safety gates | Consent, own-voice checks, verification, representative gate, disclosure, approval mode, emergency stop: all tested. |
| Privacy | Per-user envelope encryption, export, full deletion, retention job, cross-user sweep. |
| Cost control | Provider-reported usage, exact per-call cost, daily/monthly limits enforced, small-model-first routing, caching. |
| Packaging | All four images build; the CPU stack ran in containers (enrollment, both engines cloned a voice, KB search, deletion). |

## Must do before a wider launch
1. **GPU validation.** Run both benchmarks on the target GPU; live voice is not real time on CPU (first audio p50 9.9 s).
2. **TLS and a reverse proxy** (wss://), secure cookie or short-lived tokens, CORS locked to the real origin.
3. **Secrets in a KMS**; master-key rotation procedure.
4. **Paid LLM/STT tier or a reachable fallback** (Ollama or second provider); the free tier dropped 1 of 24 answers under 8 concurrent users.
5. **Multi-replica support**: move live-session registry and rate limits fully to Redis pub/sub; object storage for audio.
6. **Observability**: structured logs, metrics (latency stages are already recorded per user), alerting on worker health.
7. **Backups** of Postgres and encrypted storage, and a tested restore.
8. **Human evaluation** of clone quality and a misuse review before letting anyone but the owner enroll.
9. **CI for e2e**: the Playwright suite needs the full stack and a provider key; today it runs locally.

## Capacity (measured, CPU, 4 vCPU)
See `benchmarks/results/LATENCY.md`. Text answers scale with Groq; the CPU-bound parts are voice
synthesis (one request at a time per worker) and the reranker.
