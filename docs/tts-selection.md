# Phase 6: TTS engine selection

Source: `benchmarks/results/tts_benchmark_20261210T181729Z.json` (summary in `benchmarks/results/LATEST.md`).
Setup: the same 6 sentences were cloned for 3 LibriSpeech speakers (CC BY 4.0), using one reference clip and its transcript per speaker. Other clips by the same speaker were held out as ground truth. Hardware: 4 vCPU, no GPU. Both engines ran through their worker services exactly as the app runs them. During part of the run other test suites were using the same CPU, so **RTF and generation time are pessimistic**.

| | Chatterbox Turbo | Qwen3-TTS 0.6B Base |
|---|---|---|
| ECAPA similarity to the owner's held-out speech | 0.659 | **0.717** |
| Clips verified as the owner (sim > 0.5 and above every impostor) | 88.9% | **94.4%** |
| WER / CER (Whisper small) | 0.052 / 0.045 | 0.051 / 0.045 |
| Median F0 shift (semitones) | **0.94** | 1.17 |
| Articulation-rate deviation | **12.4%** | 13.4% |
| Long silences / repeated words | 0 / 0 | 0 / 0 |
| CPU real-time factor | **3.0** | 7.7 |
| Languages | English only | 10 (no Hindi, no Gujarati) |
| Maintenance | retired by Resemble AI in Aug 2026 | maintained |

## Current default: ZipVoice Distill int8 (2026-12-16)
Qwen3-TTS and Chatterbox Turbo ran out of memory on an 8 GB PC, where Docker gets 3.5 GB. ZipVoice runs
there in about 1 GB. Quick check on that PC, 4 threads, the same 3 LibriSpeech speakers, 2 full sentences
each: ECAPA similarity 0.70-0.83 to held-out clips, RTF 0.95-1.26. Sentences and setup differ from the
table above, so this is not a direct comparison. Very short phrases ("Yes, exactly.") score lower (0.39-0.50)
and take about 5 s. Pocket TTS int8 was faster (RTF about 0.75) but matched the speakers poorly
(0.15-0.44), so it was not used. ZipVoice's weights are CC-BY-NC: non-commercial use only.

Qwen3-TTS and Chatterbox can still be started by hand (`tts_workers/README.md`) and added to `VT_TTS_WORKERS`.

## Earlier decision (bigger machines)
- **The default is Qwen3-TTS.** The spec ranks voice similarity first, and Qwen3 was more similar on every speaker with the same intelligibility. It is also maintained, and it covers more languages.
- **On CPU-only machines the live agent uses Chatterbox Turbo.** Neither engine is real-time on 4 CPU cores (RTF > 1), but Chatterbox is 2.6x faster. That speed is the difference between a slow reply and an unusable one. Voice Studio and other offline work still default to Qwen3.
- **The GPU numbers are not measured yet.** Tirth's GPU has not been benchmarked. The 1.7B Qwen model and GPU RTF must be run with `benchmarks/tts_benchmark.py` on a CUDA machine before any real-time claim.
- **No human ratings yet.** Naturalness and human-judged similarity need listeners. The app collects these ratings (`POST /benchmarks/ratings`), and they are reported separately from the objective metrics.
- **Not equivalent to "percent identical".** An ECAPA cosine of 0.72 means a speaker-verification model treats the clone as the same speaker. It is not a percentage of sameness.
