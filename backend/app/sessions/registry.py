"""Live sessions per user, so the global emergency stop can reach all of them."""
import uuid
from collections import defaultdict

_live: dict[uuid.UUID, set] = defaultdict(set)


def add(user_id: uuid.UUID, handle) -> None:
    _live[user_id].add(handle)


def remove(user_id: uuid.UUID, handle) -> None:
    _live[user_id].discard(handle)


def of(user_id: uuid.UUID) -> list:
    return list(_live.get(user_id, ()))
