# Latency and load (CPU only, 4 vCPU)

Raw: `latency_20261210T192536Z.json` · 2026-12-10T19:20:16.835214+00:00

| Stage | n | p50 ms | p95 ms |
|---|---|---|---|
| STT groq: end of speech → final transcript (WER 2.4%) | 23 | 1054.0 | 1636.8 |
| STT local: end of speech → final transcript (WER 2.6%) | 23 | 2618.0 | 3829.4 |
| Typed question → first LLM token | 12 | 1097.6 | 1321.7 |
| Typed question → full text answer | 12 | 1137.3 | 1369.3 |
| Typed question → first cloned-voice audio (Chatterbox, CPU) | 5 | 9921.6 | 15956.6 |
| KB search, 20 in parallel | 20 | 2267.3 | 2826.5 |

Load: 8 users × 3 questions at once: 23 answered, 1 errors, median user p50 first token 1495.2 ms, worst user p95 7515.8 ms, wall 13.0 s.

Errors: all providers failed: [{'model': 'groq:openai/gpt-oss-20b', 'error': 'groq:openai/gpt-oss-20b HTTP 429: {"error":{"message":"Rate limit reached for model `openai/gpt-oss-20b` in organization `org_01krx82gmvf5f991kytmkk67n5` service tier `on_demand` on tokens per minute '}, {'model': 'groq:openai/gpt-oss-20b', 'error': 'groq:openai/gpt-oss-20b HTTP 429: {"error":{"message":"Rate limit reached for model `openai/gpt-oss-20b` in organization `org_01krx82gmvf5f991kytmkk67n5` service tier `on_demand` on tokens per minute '}, {'model': 'groq:openai/gpt-oss-20b', 'error': 'groq:openai/gpt-oss-20b HTTP 429: {"error":{"message":"Rate limit reached for model `openai/gpt-oss-20b` in organization `org_01krx82gmvf5f991kytmkk67n5` service tier `on_demand` on tokens per minute '}, {'model': 'ollama:qwen3:4b', 'error': 'ollama:qwen3:4b unreachable: ConnectError'}, {'model': 'ollama:qwen3:4b', 'error': 'ollama:qwen3:4b unreachable: ConnectError'}, {'model': 'ollama:qwen3:4b', 'error': 'ollama:qwen3:4b unreachable: ConnectError'}]
