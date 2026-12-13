# Security and privacy

## Consent and misuse prevention
- **Consent before recording.** No profile exists without an explicit, versioned consent record
  that stores the exact statement text, the time and the IP address. Revoking it deactivates every
  profile built on it, and synthesis then refuses with 403.
- **Own voice only.** Each sample is checked for multiple speakers (windowed ECAPA), and every new
  sample must match the profile's earlier samples (cosine ≥ 0.5). A second person cannot be mixed
  into someone else's profile.
- **Representative mode is gated.** It needs a verified owner (a live random phrase plus a voice
  match) and a separate `representative_mode` consent. Every session opens with a spoken and
  on-screen AI disclosure. The meeting copilot speaks only drafts that the owner approved.
- **Disclosure before the first word.** In meeting modes the disclosure is queued ahead of the
  first answer in the same audio stream, so listeners always hear it first. It counts as given
  only once its audio was fully sent; if it was cut off, it is repeated. There is no setting to
  skip it.
- **Practice is private.** Practice mode asks the questions itself and only the owner hears the
  answers. The old "interview" mode, which spoke answers to whoever asked, was removed.
- **Style matching, not evasion.** Answers copy the owner's own wording habits (fillers,
  sentence length, openers, pace) learned from their own transcribed speech. Nothing is built to
  hide that the voice is synthetic: exported audio stays labelled and meetings hear the disclosure.
- **AI audio is labelled.** Every exported file carries an "AI-generated" WAV comment and an
  `X-Synthetic` header. Downloads are named `…-AI-generated.wav`.
- **Not built, on purpose.** There is no hidden recording, no undisclosed impersonation, no
  bypass of verification and no detection evasion. The live page tells users to run it only
  where everyone present knows an AI is assisting.
- **Human control.** Pause, stop speaking, takeover and a global emergency stop (`POST
  /emergency-stop`) work in every mode. Takeover stops AI speech at once and keeps transcribing.

## Data protection
- **Per-user encryption.** Each user has an AES-256-GCM data key, wrapped by the master key
  (`VT_MASTER_KEY`). Audio, documents and speaker embeddings are encrypted, and the storage key is
  bound as associated data, so a ciphertext cannot be moved to another record. A test asserts that
  raw files on disk are not WAV.
- **Passwords and tokens.** Passwords are hashed with Argon2id. JWT access and refresh tokens carry
  a token version, and "sign out everywhere" revokes all of them.
- **Ownership checks.** Every query is scoped to its owner. A foreign id returns 404, the same as a
  missing one. A test sweeps every resource across two users.
- **Rate limits.** Registration is limited to 5 per hour per IP and login to 10 per 5 minutes. The
  LLM is limited per user per minute, and daily and monthly spend limits are enforced before each
  call.
- **Audit log.** Consent, enrollment, synthesis, verification, deletion, export and emergency stop
  are all logged.
- **User control of data.** Export downloads every record as JSON. Account deletion removes all
  rows and all stored files. A retention job deletes samples and conversations older than the
  user's setting.

## Secrets
- **Environment only.** API keys and secrets are read from the environment and are never
  committed. `.env` is git-ignored, and `.env.example` holds placeholders only.
- **Redacted results.** Provider error messages are redacted before benchmark results are written.

## Known gaps
- **Owner verification has limits.** It can be passed by a live clone of the owner's own voice
  (see limitations.md).
- **No transport security in development.** Production must terminate TLS, so the WebSocket runs
  as wss://.
- **Master key storage.** The master key sits in an environment variable. Production should use a
  KMS or HSM, and key rotation is not automated.
- **Token in the WebSocket URL.** Browsers cannot set WebSocket headers, so the token travels in
  the query string. Keep access tokens short-lived and strip query strings from proxy logs.
