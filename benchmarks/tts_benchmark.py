"""Phase 6: compare TTS engines on one identical dataset.

For each LibriSpeech speaker: clip 0 is the cloning reference (with its transcript), clips 2+
are held out as ground truth. Every engine synthesizes the same sentences for every speaker.
Engines are called through their running workers (tts_workers/), exactly as the app does.

usage: python benchmarks/tts_benchmark.py [--engines chatterbox-turbo,qwen3-tts] [--out DIR]
"""
import argparse
import base64
import datetime as dt
import io
import json
import platform
import statistics as st
import sys
import time
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.audio import io as aio  # noqa: E402
from app.audio.preprocessing import pipeline  # noqa: E402
from app.voice.evaluation import metrics  # noqa: E402

WORKERS = {"chatterbox-turbo": "http://localhost:8101", "qwen3-tts": "http://localhost:8102"}
SENTENCES = [
    "Yes, that works for me.",
    "I built a retrieval pipeline that combines keyword search with vector similarity.",
    "Could you tell me a little more about the team and how you measure success?",
    "The API handles about twelve hundred requests per second with a median latency of "
    "forty milliseconds.",
    "Honestly, the hardest part was debugging the CUDA memory errors during training.",
    "When the model was too slow, I quantized it to eight bits and cached the speaker "
    "conditioning, which cut the response time roughly in half.",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default=",".join(WORKERS))
    ap.add_argument("--out", default=str(ROOT / "benchmarks/results"))
    ap.add_argument("--token", default="devtoken")
    args = ap.parse_args()
    fx = ROOT / "benchmarks/fixtures/librispeech"
    meta = json.loads((fx / "index.json").read_text())
    by: dict[int, list] = {}
    for m in meta:
        by.setdefault(m["speaker_id"], []).append(
            (aio.decode((fx / m["file"]).read_bytes()), m["text"].lower()))
    refs = {s: metrics.speaker_profile([a for a, _ in clips[2:]]) for s, clips in by.items()}
    rows, health = [], {}
    for engine in args.engines.split(","):
        c = httpx.Client(base_url=WORKERS[engine], timeout=900,
                         headers={"X-Worker-Token": args.token})
        health[engine] = c.get("/health").json()
        for spk, clips in by.items():
            ref_audio = pipeline.process(clips[0][0]).audio
            r = c.post("/prepare", json={"voice_id": f"bench-{spk}", "ref_text": clips[0][1],
                                         "ref_audio_b64": base64.b64encode(
                                             aio.encode_wav(ref_audio, 16000)).decode()})
            r.raise_for_status()
            impostors = [e for s, p in refs.items() if s != spk for e in p["emb"]]
            for i, text in enumerate(SENTENCES):
                t = time.perf_counter()
                r = c.post("/synthesize", json={"voice_id": f"bench-{spk}", "text": text})
                r.raise_for_status()
                wall = time.perf_counter() - t
                audio = aio.decode(r.content)
                m = metrics.evaluate(audio, text, refs[spk], impostors)
                rows.append({"engine": engine, "speaker": spk, "sentence": i, "text": text,
                             "gen_s": float(r.headers["X-Gen-Ms"]) / 1000, "wall_s": wall,
                             "rtf": float(r.headers["X-RTF"]), **m})
                print(f"{engine} spk={spk} s{i} sim={m['speaker_sim']:.3f} "
                      f"wer={m['wer']:.2f} rtf={rows[-1]['rtf']:.2f}", flush=True)
    summary = summarize(rows)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    hw = {"platform": platform.platform(), "machine": platform.machine(),
          "cpu_count": __import__("os").cpu_count(), "gpu": None}
    report = {"created": stamp, "hardware": hw, "workers": health, "sentences": SENTENCES,
              "speakers": list(by), "summary": summary, "rows": rows}
    (out / f"tts_benchmark_{stamp}.json").write_text(json.dumps(report, indent=1))
    (out / "LATEST.md").write_text(markdown(report))
    print(markdown(report))


KEYS = ["speaker_sim", "impostor_sim_max", "wer", "cer", "f0_median_shift_semitones",
        "f0_distribution_w1_semitones", "art_rate_dev_pct", "long_internal_silences",
        "repeated_words", "rtf", "gen_s"]


def summarize(rows):
    out = {}
    for e in sorted({r["engine"] for r in rows}):
        rs = [r for r in rows if r["engine"] == e]
        out[e] = {k: {"mean": round(st.mean(abs(r[k]) if k.endswith(("shift_semitones",
                                                                       "dev_pct")) else r[k]
                                             for r in rs if r[k] is not None), 4),
                      "p90": round(float(np.percentile([r[k] for r in rs if r[k] is not None],
                                                       90)), 4)}
                  for k in KEYS}
        out[e]["n"] = len(rs)
        out[e]["verified_as_speaker_pct"] = round(100 * st.mean(
            r["speaker_sim"] > 0.5 and r["speaker_sim"] > r["impostor_sim_max"] for r in rs), 1)
    return out


def markdown(rep):
    s = rep["summary"]
    engines = list(s)
    lines = [f"# TTS benchmark {rep['created']}", "",
             f"Hardware: {rep['hardware']['platform']}, {rep['hardware']['cpu_count']} CPU, "
             "no GPU. Same {n} sentences × {k} LibriSpeech speakers for every engine; held-out "
             "recordings of each speaker are the ground truth.".format(
                 n=len(rep["sentences"]), k=len(rep["speakers"])), "",
             "| metric (mean) | " + " | ".join(engines) + " |",
             "|---|" + "---|" * len(engines)]
    labels = {"speaker_sim": "ECAPA similarity to owner (↑)",
              "impostor_sim_max": "max similarity to other speakers (↓)",
              "wer": "WER (↓)", "cer": "CER (↓)",
              "f0_median_shift_semitones": "|median F0 shift| semitones (↓)",
              "f0_distribution_w1_semitones": "F0 distribution distance, semitones (↓)",
              "art_rate_dev_pct": "|articulation-rate deviation| % (↓)",
              "long_internal_silences": "silences > 1 s per utterance (↓)",
              "repeated_words": "repeated-word glitches (↓)", "rtf": "real-time factor, CPU (↓)",
              "gen_s": "generation time per sentence, s (↓)"}
    for k, label in labels.items():
        lines.append(f"| {label} | " + " | ".join(f"{s[e][k]['mean']:.3f}" for e in engines) + " |")
    lines.append("| verified as owner (sim > 0.5 and > impostors) | " +
                 " | ".join(f"{s[e]['verified_as_speaker_pct']}%" for e in engines) + " |")
    lines += ["", "Human naturalness/similarity ratings: not yet collected (rate in the app's "
              "Voice Comparison Lab).", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
