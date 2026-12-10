"""Conversation state machine. Transitions not listed are rejected (and reported), so a bug
can't silently put the agent into a state where it talks over people."""
import enum


class S(enum.StrEnum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    QUESTION_READY = "QUESTION_READY"
    GENERATING = "GENERATING"
    SPEAKING = "SPEAKING"
    PAUSED = "PAUSED"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


ALLOWED: dict[S, set[S]] = {
    S.IDLE: {S.LISTENING, S.PAUSED},
    S.LISTENING: {S.TRANSCRIBING, S.PAUSED, S.IDLE, S.ERROR},
    S.TRANSCRIBING: {S.LISTENING, S.QUESTION_READY, S.PAUSED, S.ERROR},
    S.QUESTION_READY: {S.GENERATING, S.LISTENING, S.PAUSED, S.CANCELLED},
    S.GENERATING: {S.SPEAKING, S.LISTENING, S.CANCELLED, S.PAUSED, S.ERROR},
    S.SPEAKING: {S.LISTENING, S.CANCELLED, S.PAUSED, S.ERROR},
    S.CANCELLED: {S.LISTENING, S.IDLE, S.PAUSED},
    S.PAUSED: {S.LISTENING, S.IDLE},
    S.ERROR: {S.LISTENING, S.IDLE},
}


class InvalidTransition(RuntimeError):
    pass


class FSM:
    def __init__(self, on_change=None):
        self.state = S.IDLE
        self.history: list[tuple[S, S, str]] = []
        self.on_change = on_change

    def to(self, new: S, reason: str = "") -> None:
        if new == self.state:
            return
        if new not in ALLOWED[self.state]:
            raise InvalidTransition(f"{self.state} -> {new} ({reason})")
        self.history.append((self.state, new, reason))
        old, self.state = self.state, new
        if self.on_change:
            self.on_change(old, new, reason)
