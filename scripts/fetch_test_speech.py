"""Fetch a small multi-speaker human-speech fixture set from LibriSpeech (CC BY 4.0) via the
Hugging Face mirrors used by the transformers test suite. Writes FLAC + transcript JSON."""
import io
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import hf_hub_download

SOURCES = [
    ("hf-internal-testing/librispeech_asr_dummy", "clean/validation-00000-of-00001.parquet"),
    ("sanchit-gandhi/librispeech_asr_dummy",
     "data/test.clean-00000-of-00001-f9b7d4171ec2790c.parquet"),
    ("sanchit-gandhi/librispeech_asr_dummy",
     "data/train.clean.100-00000-of-00001-8bf917d0dcd72979.parquet"),
]
PER_SPEAKER = 6

out = Path(sys.argv[1] if len(sys.argv) > 1 else "benchmarks/fixtures/librispeech")
out.mkdir(parents=True, exist_ok=True)
meta = []
for repo, fname in SOURCES:
    t = pq.read_table(hf_hub_download(repo, fname, repo_type="dataset")).to_pandas()
    t = t.assign(dur=t.audio.map(lambda a: sf.info(io.BytesIO(a["bytes"])).duration))
    t = t[(t.dur > 4) & (t.dur < 15)].head(PER_SPEAKER)
    for _, r in t.iterrows():
        name = f"{r.speaker_id}-{r.chapter_id}-{r.id.split('-')[-1]}.flac"
        (out / name).write_bytes(r.audio["bytes"])
        meta.append({"file": name, "speaker_id": int(r.speaker_id), "text": r.text,
                     "duration_s": round(float(r.dur), 2)})
(out / "index.json").write_text(json.dumps(meta, indent=1))
(out / "LICENSE.txt").write_text("LibriSpeech ASR corpus, Panayotov et al. 2015, CC BY 4.0. "
                                 "https://www.openslr.org/12\n")
print(f"{len(meta)} clips, speakers {sorted({m['speaker_id'] for m in meta})}")
