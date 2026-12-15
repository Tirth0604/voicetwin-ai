# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Voice engine shows "offline" | the `tts` container is still starting or was killed for memory | `docker compose ps`, `docker compose logs tts`; then `docker compose up -d`. `VT_WORKER_TOKEN` must match on both sides. |
| Chatterbox worker fails with `'NoneType' object is not callable` | Perth watermarker needs `pkg_resources` | install `setuptools<81` in the worker environment |
| First clone of a voice takes longer | the app transcribes the reference clip with Whisper and may download the model | later calls reuse the prepared voice; the models volume keeps downloads across restarts |
| Live voice answers start late | CPU speech takes about as long to make as to play, and the language model runs on the same CPU | use the "short" answer style; close other heavy programs |
| `groq HTTP 429` in errors | only with the optional cloud route: Groq free-tier limits | go back to the local models (remove `VT_LLM_*` and `VT_STT_ORDER` from `.env`) |
| First answer fails with `local:… unreachable` | the `llm` container is still downloading its model (about 1 GB, first start only) | wait until `docker compose ps` shows `llm` as healthy |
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
