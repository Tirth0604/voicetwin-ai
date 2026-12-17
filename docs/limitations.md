# Known limitations

These are the things this build does not do, or does only partly. Each one is either untested,
missing, or measured below the spec.

## Not measured
- **GPU performance.** Every number comes from a 4-vCPU container with no GPU. The default
  setup is CPU only. Real-time voice claims
  need `benchmarks/tts_benchmark.py` and `benchmarks/latency_load.py` run on a CUDA machine.
- **Human ratings.** The studio and comparison lab collect MOS-style ratings, but nobody has rated
  anything yet. Similarity is measured only by a speaker-verification model (ECAPA cosine).
- **The owner's real voice.** Cloning was benchmarked on LibriSpeech speakers, not on Tirth.

## Slow on CPU
- **Cloned-voice answers start late.** On CPU, a typed question reaches its first cloned-voice
  audio in 9.9 s at p50 and 16 s at p95, because Chatterbox runs at an RTF of about 3. Text answers
  are fast: first token in 1.1 s at p50. Live voice needs a GPU.
- **Parallel knowledge-base searches queue up.** Twenty searches at once take 2.3 s at p50,
  because the cross-encoder reranker shares the CPU.

## Missing features from the spec
- **Optional providers.** There are no Deepgram (STT) or ElevenLabs (TTS) adapters, because
  there were no keys to verify them with. The config field for Deepgram exists, but no adapter
  uses it.
- **Small local language model.** The default answers come from Qwen2.5 1.5B so that everything fits on
  an 8 GB PC. It is weaker than the cloud models the older numbers on this page were measured with. Set
  `LOCAL_LLM` to a bigger GGUF model if you have the memory.
- **ZipVoice is non-commercial.** Its weights are CC-BY-NC, and unlike Chatterbox it adds no audio
  watermark. Exported files still carry the "AI-generated" label in their metadata.
- **Mock interview and meeting extras.** The mock interview page is the live agent with interview
  answer styles. It does not generate questions from a job description and does not score your
  answers. The meeting copilot drafts answers and waits for approval. It does not write meeting
  summaries or action-item lists. Conversation summaries exist only to keep long sessions within
  the model's context.
- **Transcripts and reconnects.** Only final transcripts are produced (no partial ones), and the
  browser does not reconnect a dropped WebSocket automatically.
- **Languages.** English is tested. Qwen3-TTS supports 10 languages. Hindi and Gujarati cloning are
  not supported by the chosen engines.

## Accuracy caveats
- **Tuned on our own labels.** The question detector and the LLM router were tuned on our own
  labelled sets: 50 questions, 10 fragments and 40 routing examples. Their scores (detector F1 1.0,
  router agreement 97.5 %) are likely optimistic on real speech.
- **Second-person questions.** Questions phrased as "you", such as "where did you work?", are
  matched to third-person documents through a lower cosine threshold (0.5). That helps recall, but
  a loosely related chunk can now reach the prompt. The system prompt still tells the model to say
  it is not sure when the context does not answer.
- **Owner verification has limits.** It checks a random phrase (liveness) plus ECAPA similarity. A
  real-time clone of the owner's own voice reading the phrase could pass it. It proves "this
  sounds like the enrolled voice and is live", not identity.

## Operational limits
- **Groq free tier.** It allows 20 Whisper requests per minute and caps gpt-oss tokens per minute.
  In the 8-user load test, 1 of 24 answers failed on that cap; no fallback LLM was reachable.
- **Single-node design.** Live session handles (emergency stop) are held in process memory. More
  than one API replica needs a shared channel, such as Redis pub/sub.
- **Local file storage.** Encrypted audio is stored on the local filesystem. Object storage is not
  implemented.
