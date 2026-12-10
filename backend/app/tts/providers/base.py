from dataclasses import dataclass
from typing import Protocol


@dataclass
class SynthResult:
    wav: bytes
    engine: str
    gen_ms: float
    audio_s: float
    rtf: float
    prepared_ms: float | None = None  # set when speaker conditioning had to be (re)built


class TTSProvider(Protocol):
    name: str

    async def health(self) -> dict: ...

    async def synthesize(self, voice_key: str, text: str, language: str,
                         reference: "Reference") -> SynthResult: ...


@dataclass
class Reference:
    wav: bytes
    text: str | None
