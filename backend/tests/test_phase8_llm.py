"""LLM gateway against the real Groq API (skipped without GROQ_API_KEY). Token and cost
accounting is checked against the provider's own usage report, not estimates."""
import asyncio
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import SessionLocal, engine
from app.llm import gateway
from app.llm.routing.router import route
from app.models.entities import ApiUsageRecord, User
from tests.conftest import make_user

needs_groq = pytest.mark.skipif(not os.environ.get("GROQ_API_KEY"), reason="GROQ_API_KEY unset")
LABELS = Path(__file__).resolve().parents[2] / "benchmarks/datasets/routing_labels.json"


def test_router_agreement_on_labelled_set():
    data = json.loads(LABELS.read_text())
    acc = sum(route(q).tier == label for q, label in data) / len(data)
    assert acc >= 0.85, acc


def test_personal_questions_flagged():
    assert route("Tell me about yourself").personal
    assert route("What projects have you built with your team?").personal
    assert not route("What is Docker?").personal


async def _user(client) -> User:
    await make_user(client)
    async with SessionLocal() as db:
        return (await db.scalars(select(User))).one()


async def _collect(user, q, **kw):
    out = []
    async for ev in gateway.generate(user, [{"role": "user", "content": q}], q, **kw):
        out.append(ev)
    return "".join(x for x in out if isinstance(x, str)), out[-1]


@needs_groq
async def test_stream_and_exact_accounting(client):
    get_settings.cache_clear()
    user = await _user(client)
    text, done = await _collect(user, "In one sentence, what is Docker?", use_cache=False)
    assert text and done.model == "groq:openai/gpt-oss-20b" and done.ttft_ms is not None
    async with engine.connect() as conn:
        rec = (await conn.execute(select(ApiUsageRecord))).one()
    assert rec.input_tokens == done.usage["input_tokens"] > 0
    assert rec.output_tokens == done.usage["output_tokens"] > 0
    expected = (rec.input_tokens * 0.17 + rec.output_tokens * 0.36) / 1e6
    assert float(rec.cost_usd) == pytest.approx(expected, rel=1e-3)


@needs_groq
async def test_complex_question_uses_120b(client):
    get_settings.cache_clear()
    user = await _user(client)
    _, done = await _collect(user, "Compare the trade-offs of B-trees and LSM trees.",
                             use_cache=False)
    assert done.model == "groq:openai/gpt-oss-120b" and done.route["tier"] == "complex"


@needs_groq
async def test_semantic_cache_hit_and_personal_never_cached(client):
    get_settings.cache_clear()
    user = await _user(client)
    await _collect(user, "What is a Docker container?")
    _, hit = await _collect(user, "what is a docker container")
    assert hit.cache == "exact" and hit.cost_usd == 0
    _, hit2 = await _collect(user, "Can you explain what a Docker container is?")
    assert hit2.cache == "semantic", hit2
    q = "Tell me about yourself and your background"
    await _collect(user, q)
    _, again = await _collect(user, q)
    assert again.cache is None


@needs_groq
async def test_fallback_when_primary_fails(client, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setattr(get_settings(), "llm_simple", "groq:no-such-model-xyz")
    user = await _user(client)
    text, done = await _collect(user, "Say hello.", use_cache=False)
    assert text and done.model == "groq:openai/gpt-oss-20b"
    assert done.attempts and "no-such-model-xyz" in done.attempts[0]["model"]


async def test_budget_exhaustion_blocks_before_calling(client):
    user = await _user(client)
    async with SessionLocal() as db:
        db.add(ApiUsageRecord(user_id=user.id, kind="llm", provider="groq", model_id="x",
                              cost_usd=5))
        await db.commit()
    with pytest.raises(gateway.BudgetExceeded):
        await _collect(user, "hello", use_cache=False)


async def test_rate_limit(client, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setattr(get_settings(), "llm_requests_per_min", 2)
    user = await _user(client)
    await gateway.rate_limit(user.id)
    await gateway.rate_limit(user.id)
    with pytest.raises(gateway.RateLimited):
        await gateway.rate_limit(user.id)


@needs_groq
async def test_concurrent_duplicate_requests_call_provider_once(client):
    get_settings.cache_clear()
    user = await _user(client)
    q = "In five words, what is Kubernetes?"
    a, b = await asyncio.gather(_collect(user, q, use_cache=False),
                                _collect(user, q, use_cache=False))
    assert a[0] == b[0]
    async with engine.connect() as conn:
        n = len((await conn.execute(select(ApiUsageRecord))).all())
    assert n == 1


async def test_usage_endpoint(client):
    t = await make_user(client)
    r = await client.get("/analytics/usage", headers={"Authorization":
                                                      f"Bearer {t['access_token']}"})
    assert r.status_code == 200 and r.json()["total_usd"] == 0
