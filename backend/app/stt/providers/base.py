from dataclasses import dataclass, field
from typing import Protocol

import numpy as np


@dataclass
class Segment:
    start: float
    end: float
    text: str
    confidence: float | None = None


@dataclass
class Transcript:
    text: str
    provider: str
    model: str
    language: str | None
    audio_s: float
    latency_ms: float
    confidence: float | None = None
    segments: list[Segment] = field(default_factory=list)
    cost_usd: float = 0.0


class STTError(RuntimeError):
    pass


class STTProvider(Protocol):
    name: str
    model: str
    streaming: bool  # True only for providers with a native streaming protocol

    def available(self) -> bool: ...

    async def transcribe(self, audio: np.ndarray, language: str | None = None,
                         prompt: str | None = None) -> Transcript: ...
