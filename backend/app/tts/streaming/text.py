"""Text side of streaming speech: safe sentence segmentation of an LLM token stream, and
normalization of text for speech (numbers, dates, acronyms, symbols, pronunciation dict).
Display text keeps the original; only the speech copy is normalized."""
import re

from num2words import num2words

ABBREV = {"e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr.", "prof.", "approx.", "no."}
SPELL_OUT = {"API", "SQL", "AWS", "GPU", "CPU", "RAM", "URL", "HTTP", "HTTPS", "JSON", "UI",
             "UX", "ML", "AI", "LLM", "RAG", "TTS", "STT", "VAD", "IVR", "AUC", "SDK", "CI",
             "CD", "IoT", "ONNX"}
DEFAULT_PRONUNCIATIONS = {"PostgreSQL": "Postgres Q L", "pgvector": "P G vector",
                          "Kubernetes": "Kubernetes", "FastAPI": "Fast A P I", "Nginx":
                          "engine X", "kubectl": "kube control", "SQLite": "S Q Lite",
                          "GitHub": "Git Hub", "ONNX": "onyx", "CUDA": "cuda", "JSON": "jason",
                          "vLLM": "V L L M", "IoT": "I O T"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


class SentenceSegmenter:
    """Feed token deltas; get back complete, speakable segments as soon as they're safe."""

    def __init__(self, min_words: int = 4, max_words: int = 28):
        self.buf = ""
        self.min_words, self.max_words = min_words, max_words

    def feed(self, delta: str) -> list[str]:
        self.buf += delta
        out = []
        while True:
            seg = self._cut()
            if seg is None:
                return out
            out.append(seg)

    def _cut(self) -> str | None:
        for m in re.finditer(r"[.!?]+[\"')\]]?(\s+)", self.buf):
            cand = self.buf[:m.start(1)]
            last = cand.split()[-1].lower() if cand.split() else ""
            if last in ABBREV or re.search(r"\d\.$", cand) and not m.group(1):
                continue
            if len(cand.split()) < self.min_words:
                continue
            self.buf = self.buf[m.end():]
            return cand.strip()
        words = self.buf.split()
        if len(words) > self.max_words:  # very long sentence: break at a clause boundary
            m = None
            for m in re.finditer(r"[,;:]\s+", self.buf):
                if len(self.buf[:m.start()].split()) >= self.min_words * 2:
                    break
            if m and len(self.buf[:m.start()].split()) >= self.min_words * 2:
                seg, self.buf = self.buf[:m.start() + 1], self.buf[m.end():]
                return seg.strip()
        return None

    def flush(self) -> list[str]:
        seg, self.buf = self.buf.strip(), ""
        return [seg] if seg else []


def strip_markdown(t: str) -> str:
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"^\s*([-*•]|\d+\.)\s+", "", t, flags=re.M)
    t = re.sub(r"[*_#>]+", "", t)
    t = re.sub(r"https?://\S+", "a link", t)
    return re.sub(r"\s+", " ", t).strip()


def _num(m: re.Match) -> str:
    s = m.group(0).replace(",", "")
    try:
        if "." in s:
            return num2words(float(s))
        n = int(s)
        if 1900 <= n <= 2099 and len(s) == 4:
            return num2words(n, to="year")
        return num2words(n)
    except (ValueError, OverflowError):
        return m.group(0)


def normalize(t: str, pronunciations: dict[str, str] | None = None) -> str:
    t = strip_markdown(t)
    for word, say in {**DEFAULT_PRONUNCIATIONS, **(pronunciations or {})}.items():
        t = re.sub(rf"\b{re.escape(word)}\b", say, t)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: f"{MONTHS[int(m.group(2)) - 1]} "
               f"{num2words(int(m.group(3)), to='ordinal')}, {m.group(1)}", t)
    t = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)", lambda m: f"{m.group(1)} dollars", t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s?%", lambda m: f"{m.group(1)} percent", t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s?ms\b", lambda m: f"{m.group(1)} milliseconds", t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s?([kK])\b", lambda m: f"{m.group(1)} thousand", t)
    t = re.sub(r"(\d+(?:\.\d+)?)[xX]\b", lambda m: f"{m.group(1)} times", t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s?B\b", lambda m: f"{m.group(1)} billion", t)
    t = re.sub(r"\b\d[\d,]*(?:\.\d+)?\b", _num, t)
    t = re.sub(r"\b([A-Z]{2,5})s?\b", lambda m: " ".join(m.group(1))
               if m.group(1) in SPELL_OUT else m.group(0), t)
    t = t.replace("&", " and ").replace("/", " or ").replace("+", " plus ").replace("=",
                                                                                     " equals ")
    return re.sub(r"\s+", " ", t).strip()
