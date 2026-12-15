# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `/tts/engines` shows `ConnectError` | voice workers not running | `docker compose up -d tts-chatterbox` (first start downloads the model, give it a few minutes), or start it by hand (see `tts_workers/README.md`). `VT_WORKER_TOKEN` must match on both sides. |
| Chatterbox worker fails with `'NoneType' object is not callable` | Perth watermarker needs `pkg_resources` | install `setuptools<81` in the worker environment |
| First synthesis takes a minute | model download + first-use conditioning | later calls reuse the cached voice; the models volume keeps downloads across restarts |
| Live voice answers start ~10 s late | CPU synthesis (RTF ≈ 3 for Chatterbox on 4 cores) | use text-only answers, or run the worker by hand on a GPU (`tts_workers/README.md`, `VT_HAS_GPU=true`) |
| `groq HTTP 429` in errors | Groq free tier: 20 Whisper requests/min, and a tokens-per-minute cap on gpt-oss | live sessions fall back to local Whisper automatically; for answers add an Ollama fallback (`VT_OLLAMA_URL`) or a paid Groq tier |
| Every sample is rejected "too little speech" | microphone muted, or the browser picked a virtual device | check the input level on the live page; record 5–15 s of continuous reading |
| Sample rejected "more than one voice" | another person or a TV in the background | record alone; the check uses ECAPA embeddings over windows |
| Sample rejected "does not match the other samples" | a different person recorded into the profile | only the profile owner may record; start a new profile if the first samples were wrong |
| Verification fails although it's you | phrase misread, or very noisy room | request a new phrase and read it exactly; words must match ≥ 75 % |
| Representative mode refused | profile not verified, or no representative consent | verify on the Enrollment page, then give the representative authorization |
| Agent says "I'm not sure about that one" | the knowledge base has nothing relevant | upload the document that answers it; test with "Test retrieval" on the Knowledge base page |
| 402 / "budget reached" | daily or monthly limit hit | raise it in Settings or wait for the period to reset |
| WebSocket closes with 4401 | access token expired | sign in again (the REST client refreshes automatically; the socket uses the token it opened with) |
| Browser shows CORS errors | frontend served from another origin | set `VT_CORS_ORIGINS='["https://your-host"]'` |
| `register` returns 429 | 5 registrations per hour per IP | wait, or clear `rl:*` keys in Redis on a dev machine |
| Tests fail with `FileNotFoundError` on cwd | running from a flaky network mount | copy the repo to local disk and run there |
| Containers can't download models behind a proxy | no proxy/CA inside containers | pass `HTTPS_PROXY` and mount the proxy CA, or pre-fill the `models` volume |
| Answers fail with `all providers failed` and no Groq key | local model still downloading | `docker compose logs ollama-pull`; answers work once it finishes |
