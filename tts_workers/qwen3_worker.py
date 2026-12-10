"""Qwen3-TTS Base (zero-shot clone from reference audio + transcript). 10 languages; no Hindi
or Gujarati. Model size via VT_QWEN_MODEL (0.6B default, 1.7B for GPU)."""
import os

import numpy as np
import torch
from common import Engine, build_app

LANG = {"en": "English", "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "de": "German",
        "fr": "French", "ru": "Russian", "pt": "Portuguese", "es": "Spanish", "it": "Italian"}


class Qwen3(Engine):
    name = "qwen3-tts"
    model_id = os.environ.get("VT_QWEN_MODEL", "Qwen/Qwen3-TTS-12Hz-0.6B-Base")
    languages = set(LANG)

    def load(self):
        from qwen_tts import Qwen3TTSModel
        dev = os.environ.get("VT_DEVICE", "cpu")
        kw = {"dtype": torch.bfloat16} if dev.startswith("cuda") else {"dtype": torch.float32}
        self.m = Qwen3TTSModel.from_pretrained(self.model_id, device_map=dev, **kw)

    def prepare(self, wav_path, ref_text):
        # without a transcript Qwen falls back to x-vector only mode (lower similarity)
        return self.m.create_voice_clone_prompt(ref_audio=wav_path, ref_text=ref_text,
                                                x_vector_only_mode=not ref_text)

    def synthesize(self, cond, text, language):
        wavs, sr = self.m.generate_voice_clone(text=text, language=LANG[language],
                                               voice_clone_prompt=cond)
        self.sample_rate = sr
        return np.asarray(wavs[0], dtype=np.float32)


app = build_app(Qwen3())
