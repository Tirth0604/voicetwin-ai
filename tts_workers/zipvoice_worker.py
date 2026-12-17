"""ZipVoice Distill (k2-fsa, English) as int8 ONNX on the sherpa-onnx runtime: zero-shot cloning on
an ordinary CPU in about 1 GB of RAM. The model files are baked into the image, so it runs offline."""
import os
import re
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
from common import Engine, build_app

MAX_WORDS = 25  # longer sentences are spoken in pieces: time and memory grow faster than length


def phonemes(text: str) -> list[str]:
    """espeak-ng IPA, one token per character, punctuation kept. The runtime's own lexicon
    silently drops words it doesn't know, such as most names."""
    out: list[str] = []
    for words, punct in re.findall(r"([^,.!?;:]+)([,.!?;:]?)", re.sub(r"(?<=\d)[,.](?=\d)", "", text)):
        if not re.search(r"\w", words):
            continue
        ipa = subprocess.run(["espeak-ng", "-q", "--ipa", "-v", "en-us", "--stdin"],
                             input=words.strip(), capture_output=True, text=True, check=True).stdout
        out += [*" ".join(ipa.split()), *([punct] if punct else []), " "]
    return out[:-1]


def pieces(text: str) -> list[str]:
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        words = sentence.split()
        while len(words) > MAX_WORDS:
            # break after the last comma that fits, else between words
            cut = next((i for i in range(MAX_WORDS, 4, -1) if words[i - 1][-1] in ",;:"), MAX_WORDS)
            out.append(" ".join(words[:cut]))
            words = words[cut:]
        if words:
            out.append(" ".join(words))
    return out


class ZipVoice(Engine):
    name = "zipvoice"
    model_id = "k2-fsa/ZipVoice distill int8"
    languages = {"en"}

    def load(self):
        import sherpa_onnx
        d = Path(os.environ.get("VT_ZIPVOICE_DIR", "/models/zipvoice"))
        cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
            zipvoice=sherpa_onnx.OfflineTtsZipvoiceModelConfig(
                tokens=str(d / "tokens.txt"), encoder=str(d / "text_encoder_int8.onnx"),
                decoder=str(d / "fm_decoder_int8.onnx"), vocoder=str(d / "vocos_24khz.onnx")),
            num_threads=int(os.environ.get("VT_TTS_THREADS", "4")), provider="cpu"))
        if not cfg.validate():
            raise RuntimeError(f"ZipVoice model files missing in {d}")
        self.m = sherpa_onnx.OfflineTts(cfg)
        self.sample_rate = self.m.sample_rate
        self.gen_config = sherpa_onnx.GenerationConfig

    def prepare(self, wav_path, ref_text):
        if not (ref_text or "").strip():
            raise ValueError("ZipVoice needs the words spoken in the reference audio")
        audio, sr = sf.read(wav_path, dtype="float32", always_2d=True)
        return audio[:, 0], sr, phonemes(ref_text)

    def synthesize(self, cond, text, language):
        audio, sr, ref_tokens = cond
        g = self.gen_config()
        g.reference_audio, g.reference_sample_rate, g.num_steps = audio, sr, 4
        g.reference_text = "reference"  # unused next to tokens, but must not be empty
        g.tokens = [ref_tokens, *(p for p in map(phonemes, pieces(text)) if p)]
        out = np.asarray(self.m.generate("", g).samples, dtype=np.float32)
        if not len(out):
            raise RuntimeError("ZipVoice produced no audio")
        return out


app = build_app(ZipVoice())
