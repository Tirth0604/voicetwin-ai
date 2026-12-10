"""Question / turn-completeness detection on finalized transcripts. Rule-based so it runs in
microseconds (target < 150 ms) and its decisions are explainable."""
import re
from dataclasses import dataclass

WH = r"(what|what's|whats|why|how|when|where|which|who|whom|whose)"
AUX = r"(is|are|was|were|do|does|did|can|could|would|will|should|shall|have|has|had|may|might)"
IMPERATIVE = (r"(tell me|walk me through|explain|describe|talk about|give me|share|"
              r"help me understand|elaborate|introduce yourself|let'?s talk about)")
INCOMPLETE_END = re.compile(
    r"\b(and|or|but|so|because|the|a|an|of|to|with|for|in|on|about|like|um+|uh+|er+|my|your|"
    r"is|are|that|which|if|when)\s*[,.]?\s*$|[,\-–]\s*$|\.\.\.\s*$", re.I)
FILLER = re.compile(r"^\s*(um+|uh+|hmm+|okay|ok|right|yeah|yes|no|sure|thanks?( you)?|"
                    r"mm+hm+|got it|alright)[.!,?\s]*$", re.I)
FOLLOW_UP = re.compile(r"^\s*(and|but|so|also|what about|how about|why|then|can you|could you)"
                       r"\b|\b(that|this|it|those|them)\b.*\?\s*$", re.I)


@dataclass
class Detection:
    is_question: bool
    complete: bool
    follow_up: bool
    intent: str      # question | request | statement | filler
    reason: str


def detect(text: str) -> Detection:
    t = text.strip()
    if not t or FILLER.match(t):
        return Detection(False, True, False, "filler", "filler/backchannel")
    low = t.lower()
    incomplete = bool(INCOMPLETE_END.search(t)) and not t.endswith("?")
    last = re.split(r"(?<=[.!?])\s+", t)[-1].lower()
    follow = bool(FOLLOW_UP.search(t))
    if t.endswith("?"):
        return Detection(True, True, follow, "question", "question mark")
    for clause in (last, low):
        if re.match(rf"^\s*(so,?\s+|and,?\s+|okay,?\s+|now,?\s+)?{WH}\b", clause):
            return Detection(True, not incomplete, follow, "question", "wh-word")
        if re.match(rf"^\s*(so,?\s+|and,?\s+|okay,?\s+|now,?\s+)?{AUX}\s+(you|i|we|it|this|"
                    rf"that|there|they|he|she)\b", clause):
            return Detection(True, not incomplete, follow, "question", "aux inversion")
        if re.match(rf"^\s*(so,?\s+|and,?\s+|okay,?\s+|now,?\s+|please,?\s+)?{IMPERATIVE}\b",
                    clause):
            return Detection(True, not incomplete, follow, "request", "imperative request")
    if re.search(r"\b(i (want|would like|wonder|was wondering)|i'?d like) (to know|if|whether|"
                 r"you to)\b", low):
        return Detection(True, not incomplete, follow, "request", "indirect question")
    return Detection(False, not incomplete, False, "statement", "no question cues")
