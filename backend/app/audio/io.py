"""Decode any supported container (WAV/MP3/FLAC/M4A/OGG/WebM) to mono float32 via FFmpeg."""
import subprocess
import tempfile

import numpy as np

ALLOWED_FORMATS = {"wav", "mp3", "flac", "m4a", "mp4", "ogg", "webm", "aac"}
MAX_SECONDS = 600


class AudioDecodeError(ValueError):
    pass


def probe_format(path: str) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=format_name",
                        "-of", "default=nw=1:nk=1", "-i", path], capture_output=True, timeout=30)
    if r.returncode != 0:
        raise AudioDecodeError("Not a decodable audio file")
    return r.stdout.decode().strip()


def decode(data: bytes, sr: int = 16000) -> np.ndarray:
    # temp file, not a pipe: MP4/M4A often has its index at the end and needs seeking
    with tempfile.NamedTemporaryFile() as f:
        f.write(data)
        f.flush()
        fmt = probe_format(f.name)
        if not set(fmt.split(",")) & ALLOWED_FORMATS:
            raise AudioDecodeError(f"Unsupported format: {fmt}")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", f.name, "-t", str(MAX_SECONDS + 1),
                            "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1"],
                           capture_output=True, timeout=120)
    if r.returncode != 0 or not r.stdout:
        raise AudioDecodeError("FFmpeg could not decode audio")
    audio = np.frombuffer(r.stdout, dtype=np.float32).copy()
    if len(audio) > MAX_SECONDS * sr:
        raise AudioDecodeError(f"Audio longer than {MAX_SECONDS}s")
    return audio


def encode_wav(audio: np.ndarray, sr: int) -> bytes:
    import io

    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()
