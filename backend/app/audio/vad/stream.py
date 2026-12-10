"""Streaming utterance segmenter on 32 ms frames. Only frames inside an utterance (plus a short
pre-roll so first phonemes aren't cut) are ever handed to STT."""
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import torch

from app.audio.vad import silero


@dataclass
class VADConfig:
    start_threshold: float = 0.5
    end_threshold: float = 0.35
    start_frames: int = 2          # 64 ms of speech to open an utterance
    end_silence_ms: int = 600      # endpointing: silence that closes an utterance
    pre_roll_ms: int = 300
    max_utterance_s: float = 30.0


@dataclass
class Event:
    kind: str  # speech_start | speech_end | level
    audio: np.ndarray | None = None
    prob: float = 0.0
    rms_db: float = -100.0
    meta: dict = field(default_factory=dict)


class StreamingSegmenter:
    def __init__(self, cfg: VADConfig | None = None):
        self.cfg = cfg or VADConfig()
        self.model = silero._model()
        self.model.reset_states()
        self.buf = np.zeros(0, np.float32)
        self.pre = deque(maxlen=max(1, self.cfg.pre_roll_ms // 32))
        self.utt: list[np.ndarray] = []
        self.in_speech = False
        self.speech_run = 0
        self.silence_run = 0
        self.frames_total = 0
        self.frames_sent = 0

    def feed(self, pcm: np.ndarray) -> list[Event]:
        self.buf = np.concatenate([self.buf, pcm.astype(np.float32)])
        events: list[Event] = []
        while len(self.buf) >= silero.FRAME:
            frame, self.buf = self.buf[:silero.FRAME], self.buf[silero.FRAME:]
            events += self._frame(frame)
        return events

    def _frame(self, frame: np.ndarray) -> list[Event]:
        self.frames_total += 1
        with torch.inference_mode():
            p = self.model(torch.from_numpy(frame), silero.SR).item()
        rms = 20 * np.log10(np.sqrt((frame ** 2).mean()) + 1e-9)
        ev = [Event("level", prob=p, rms_db=float(rms))] if self.frames_total % 3 == 0 else []
        cfg = self.cfg
        if not self.in_speech:
            self.pre.append(frame)
            self.speech_run = self.speech_run + 1 if p >= cfg.start_threshold else 0
            if self.speech_run >= cfg.start_frames:
                self.in_speech, self.silence_run = True, 0
                self.utt = list(self.pre)
                self.pre.clear()
                ev.append(Event("speech_start", prob=p))
            return ev
        self.utt.append(frame)
        self.silence_run = self.silence_run + 1 if p < cfg.end_threshold else 0
        too_long = len(self.utt) * silero.FRAME / silero.SR >= cfg.max_utterance_s
        if self.silence_run * 32 >= cfg.end_silence_ms or too_long:
            # drop most of the trailing silence before sending
            keep = len(self.utt) - max(self.silence_run - 4, 0)
            audio = np.concatenate(self.utt[:keep])
            self.frames_sent += keep
            self.in_speech, self.utt, self.speech_run = False, [], 0
            ev.append(Event("speech_end", audio=audio, meta={"forced": too_long}))
        return ev

    def flush(self) -> list[Event]:
        if self.in_speech and self.utt:
            audio = np.concatenate(self.utt)
            self.frames_sent += len(self.utt)
            self.in_speech, self.utt = False, []
            return [Event("speech_end", audio=audio, meta={"flushed": True})]
        return []
