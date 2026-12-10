"""Small-model-first routing. Rules are transparent and testable; a question goes to the
strong model only on explicit signals of complexity."""
import re
from dataclasses import dataclass

COMPLEX_PAT = re.compile(
    r"\b(compare|contrast|trade-?offs?|design|architect|derive|prove|step by step|why does|"
    r"optimi[sz]e|debug|complexity|algorithm|system design|scal(e|ing|ability)|explain how .* "
    r"works)\b", re.I)
PERSONAL_PAT = re.compile(
    r"\b(you|your|yourself)\b.*\b(experience|project|work(?:ed)?|job|intern(?:ship)?|company|career|built|role|background|resume|"
    r"strength|weakness|team|achievement|education|skills?|why should we|tell me about)\b|"
    r"\btell me about yourself\b", re.I)


@dataclass
class Route:
    tier: str            # simple | complex
    personal: bool       # needs verified personal knowledge (RAG), never semantic-cached
    reasoning_effort: str
    max_tokens: int


MODE_TOKENS = {"short": 120, "standard": 260, "detailed": 450, "technical": 450}


def route(question: str, mode: str = "standard", history_turns: int = 0) -> Route:
    personal = bool(PERSONAL_PAT.search(question))
    words = len(question.split())
    complex_ = bool(COMPLEX_PAT.search(question)) or words > 45 or mode == "technical" and \
        words > 20
    return Route("complex" if complex_ else "simple", personal,
                 "medium" if complex_ else "low", MODE_TOKENS.get(mode, 260))
