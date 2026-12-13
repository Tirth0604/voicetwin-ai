"""Speaking-style profile from the owner's own words, so drafted answers sound like them.
Sources: their spoken practice answers (transcribed), free-speech enrollment transcripts (not
the read-aloud scripts), the voice analysis (pace) and any explicit style preferences."""
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Message, VoiceProfile, VoiceSample

FILLERS = ["you know", "i mean", "kind of", "sort of", "basically", "actually", "honestly",
           "literally", "like", "so", "right", "okay", "um", "uh"]
CONTRACTION = re.compile(r"\b\w+'(m|re|s|ve|ll|d|t)\b", re.I)
MIN_WORDS = 25  # below this there is no signal worth imitating


def _words(t: str) -> list[str]:
    return re.findall(r"[a-z']+", t.lower())


def style_from(texts: list[str], analysis: dict | None = None,
               preferences: dict | None = None) -> tuple[dict, list[str]]:
    """Returns (style traits for the prompt, a few verbatim excerpts of the owner's speech)."""
    texts = [t.strip() for t in texts if t and t.strip()]
    joined = " ".join(texts)
    words = _words(joined)
    style: dict[str, str] = {}
    if len(words) >= MIN_WORDS:
        low = " " + " ".join(words) + " "
        rates = {f: low.count(f" {f} ") * 100 / len(words) for f in FILLERS}
        used = [f"'{f}'" for f, r in sorted(rates.items(), key=lambda x: -x[1]) if r >= 0.5][:4]
        style["fillers"] = (f"uses {', '.join(used)} naturally (about "
                            f"{sum(rates.values()):.0f} per 100 words), keep that rate"
                            if used else "rarely uses filler words; don't add any")
        sentences = [s for s in re.split(r"[.!?]+", joined) if s.split()]
        avg = len(words) / max(len(sentences), 1)
        if len(sentences) >= 2:  # unpunctuated transcripts say nothing about sentence length
            style["sentence length"] = f"about {avg:.0f} words per sentence"
        n_contr = len(CONTRACTION.findall(joined))
        style["contractions"] = "uses contractions (I'm, don't, it's)" if n_contr * 50 >= \
            len(words) else "mostly avoids contractions"
        openers = Counter(" ".join(_words(s)[:1]) for s in sentences if _words(s))
        top = [o for o, n in openers.most_common(3) if n >= 2 and o in
               {"so", "yeah", "well", "basically", "honestly", "okay", "right", "and", "i"}]
        if top:
            style["openers"] = "often starts sentences with " + ", ".join(f"'{o}'" for o in top)
    wpm = ((analysis or {}).get("summary") or {}).get("rhythm.words_per_minute")
    if wpm:
        style["pace"] = f"speaks at about {wpm:.0f} words per minute"
    style |= {str(k): str(v) for k, v in (preferences or {}).items()}
    # newest first; short excerpts keep the prompt small
    excerpts = [t[:300] for t in reversed(texts) if len(_words(t)) >= 12][:3]
    return style, excerpts


@dataclass
class StyleSource:
    texts: list[str]
    analysis: dict | None = None
    preferences: dict | None = None

    def build(self) -> tuple[dict, list[str]]:
        return style_from(self.texts, self.analysis, self.preferences)


async def load_style(db: AsyncSession, user_id, profile: VoiceProfile | None) -> StyleSource:
    owner = (await db.scalars(select(Message.display_text).where(
        Message.user_id == user_id, Message.role == "owner")
        .order_by(Message.created_at.desc()).limit(40))).all()
    free = []
    if profile:
        free = (await db.scalars(select(VoiceSample.transcript).where(
            VoiceSample.profile_id == profile.id, VoiceSample.script_id.is_(None),
            VoiceSample.transcript.is_not(None)))).all()
    return StyleSource([*free, *reversed(owner)], profile.analysis if profile else None,
                       profile.style_preferences if profile else None)
