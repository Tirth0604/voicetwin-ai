# API reference

The full machine-readable schema is [`openapi.json`](openapi.json) (regenerate with
`python -c "import json;from app.main import app;print(json.dumps(app.openapi()))"` in `backend/`).
A running API serves interactive docs at `http://localhost:8000/docs`.

All endpoints except `/health`, `/auth/register`, `/auth/login`, `/auth/refresh`, `/voice/scripts`,
`/voice/consent/statement` and `/tts/engines` need `Authorization: Bearer <access token>`.
Every resource is scoped to its owner: another user's id returns 404, never 403, so ids can't be probed.

## Auth
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | `{email, password}` (12–128 chars). 5 per hour per IP. |
| POST | `/auth/login` | returns `{access_token, refresh_token}`. 10 per 5 min per IP. |
| POST | `/auth/refresh` | `{refresh_token}` → new pair |
| POST | `/auth/logout-all` | revokes every token of the user |
| GET | `/auth/me` | email, role, budgets, retention |

## Consent and voice
| Method | Path | Notes |
|---|---|---|
| GET | `/voice/consent/statement?kind=voice_enrollment\|representative_mode` | the exact text the user accepts |
| GET/POST | `/voice/consent` | list / give (`accepted: true` required) |
| POST | `/voice/consent/{id}/revoke` | deactivates every profile built on it |
| GET | `/voice/scripts?language=en` | reading scripts and enrollment levels |
| POST/GET | `/voice/profiles` | create needs a valid, unrevoked voice consent |
| GET/DELETE | `/voice/profiles/{id}` | delete removes samples, embeddings and audio |
| POST | `/voice/profiles/{id}/samples` | multipart `file` (WAV/MP3/FLAC/M4A/WebM/OGG, ≤ 50 MB, ≤ 10 min), optional `script_id`, `transcript`, `held_out`. Returns quality report and accepted/rejected with reasons |
| GET | `/voice/profiles/{id}/samples?ranked=true` | |
| GET | `/voice/profiles/{id}/analysis` | duration-weighted acoustic summary |
| GET | `/voice/samples/{id}/audio?variant=processed\|original` | decrypted audio |
| DELETE | `/voice/samples/{id}` | |
| POST | `/voice/profiles/{id}/verify/challenge` | random phrase, valid 5 min |
| POST | `/voice/profiles/{id}/verify` | multipart `file`; passes if words ≥ 0.75 and voice ≥ 0.5 |

## Speech, language model, knowledge
| Method | Path | Notes |
|---|---|---|
| GET | `/tts/engines` | worker health |
| POST | `/tts/synthesize` | `{profile_id, text ≤ 1000, engine?}` → WAV with an "AI-generated" INFO comment; headers `X-Engine`, `X-Gen-Ms`, `X-RTF`, `X-Audio-S`, `X-Synthetic: true` |
| POST | `/llm/chat` | server-sent events `{delta}` … `{done}`; 402 when over budget |
| GET | `/analytics/usage?days=30` | cost by kind/provider/model, budget status |
| PUT | `/analytics/budget` | `{daily_budget_usd, monthly_budget_usd}` |
| POST/GET | `/kb/documents` | multipart `file` (PDF/DOCX/MD/TXT ≤ 20 MB) + `category`; same title = new version; identical file = `unchanged` |
| DELETE | `/kb/documents/{id}` | |
| GET | `/kb/search?q=&k=4` | hybrid retrieval with scores |
| GET | `/sessions`, `/sessions/{id}/messages` | history |
| GET | `/benchmarks/tts`, `/benchmarks/latency`, `/benchmarks/ratings`; POST `/benchmarks/ratings` | |

## Privacy and safety
| Method | Path | Notes |
|---|---|---|
| POST | `/emergency-stop` | stops recording, generation and playback in all of the user's live sessions |
| GET | `/privacy/export` | zip of all user records (JSON) |
| DELETE | `/privacy/account` | deletes the user, all rows and all stored files |
| PUT | `/privacy/retention` | `{retention_days: 1–3650 \| null}` |

## WebSocket `/ws/audio?token=<access token>`
Client → server:
- `{"type":"start","language":"en","stt":"groq"|"local","agent":true,"app_mode":"practice"|"meeting"|"representative","mode":"short"|"standard"|…,"profile_id":…,"engine":…,"owner_name":…,"practice_kind":"interview"|"meeting","practice_topic":…}`
- binary frames: 16 kHz mono PCM16 little-endian (≤ 64 kB each)
- `{"type":"ask","text":…}` typed question · `pause` · `resume` · `takeover` · `release` · `stop_speaking` · `{"type":"approve","draft_id":…,"text":…}` · `ping` · `stop`
- practice only: `next_question` (the agent asks) · `answer_done` (coach the answer heard so far; `ask` carries a typed answer)

Server → client (JSON): `ready`, `level`, `speech_start`, `speech_end`, `transcript.final`, `agent.ready`,
`state` (FSM), `turn` (decision: answering / not_a_question / duplicate_ignored / …), `answer.delta`,
`answer.done` (model, usage, cost, sources, latencies), `approval.required`, `disclosure`,
`playback.stop`, `takeover`, `emergency_stop`, `error`, `stopped`; practice adds `practice.question`,
`practice.heard` (the owner's answer so far) and `practice.feedback` (`score` 1–10, `strengths`,
`improvements`, `summary`). `agent.ready` carries the `style` traits learned from the owner's speech.
In `meeting` and `representative` modes the first spoken audio of a session is always the AI
disclosure (`disclosure` event, then its audio); if it is cut off it is repeated before the next answer.
`audio.chunk` is a JSON header with `bytes: n` immediately followed by one binary WAV frame.
Close code 4401 = bad token, 4000 = emergency stop.
