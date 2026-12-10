"""Chatterbox Turbo (English, 350M). Every output carries Resemble's Perth implicit watermark.
Note: Resemble AI retired Chatterbox in Aug 2026 (MIT, unmaintained)."""
import os

import numpy as np
from common import Engine, build_app


class Chatterbox(Engine):
    name = "chatterbox-turbo"
    model_id = "ResembleAI/chatterbox-turbo"
    languages = {"en"}

    def load(self):
        from chatterbox.tts_turbo import ChatterboxTurboTTS
        self.m = ChatterboxTurboTTS.from_pretrained(device=os.environ.get("VT_DEVICE", "cpu"))
        self.sample_rate = self.m.sr

    def prepare(self, wav_path, ref_text):
        self.m.prepare_conditionals(wav_path)  # reusable speaker conditioning
        return self.m.conds

    def synthesize(self, cond, text, language):
        self.m.conds = cond
        return self.m.generate(text).squeeze(0).cpu().numpy().astype(np.float32)


app = build_app(Chatterbox())
