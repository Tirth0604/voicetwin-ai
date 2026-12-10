# TTS benchmark 20261210T181729Z

Hardware: Linux-6.18.44-fc-v1478-x86_64-with-glibc2.39, 4 CPU, no GPU. Same 6 sentences × 3 LibriSpeech speakers for every engine; held-out recordings of each speaker are the ground truth.

| metric (mean) | chatterbox-turbo | qwen3-tts |
|---|---|---|
| ECAPA similarity to owner (↑) | 0.659 | 0.717 |
| max similarity to other speakers (↓) | 0.175 | 0.169 |
| WER (↓) | 0.052 | 0.051 |
| CER (↓) | 0.045 | 0.045 |
| |median F0 shift| semitones (↓) | 0.944 | 1.169 |
| F0 distribution distance, semitones (↓) | 1.214 | 1.384 |
| |articulation-rate deviation| % (↓) | 12.408 | 13.434 |
| silences > 1 s per utterance (↓) | 0.000 | 0.000 |
| repeated-word glitches (↓) | 0.000 | 0.000 |
| real-time factor, CPU (↓) | 2.997 | 7.743 |
| generation time per sentence, s (↓) | 14.122 | 41.212 |
| verified as owner (sim > 0.5 and > impostors) | 88.9% | 94.4% |

Human naturalness/similarity ratings: not yet collected (rate in the app's Voice Comparison Lab).
