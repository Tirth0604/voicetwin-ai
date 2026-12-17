"""Provider-independent LLM gateway: routing, cache, budget, rate limit, dedup, retries with
backoff, provider fallback, streaming, and exact token/cost accounting from provider usage."""
import asyncio
import hashlib
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.redis import get_redis
from app.database.session import SessionLocal
from app.llm.caching import cache
from app.llm.providers.openai_compat import (
    LLMError,
    LLMRequest,
    OpenAICompatLLM,
    Usage,
    sleep_backoff,
)
from app.llm.routing.router import Route, route
from app.models.entities import ApiUsageRecord, User


class BudgetExceeded(RuntimeError):
    pass


class RateLimited(RuntimeError):
    pass


@dataclass
class Done:
    text: str
    model: str
    route: dict
    usage: dict
    cost_usd: float
    ttft_ms: float | None
    total_ms: float
    cache: str | None = None
    attempts: list | None = None


def provider_for(key: str) -> OpenAICompatLLM:
    s = get_settings()
    if key == "local":
        return OpenAICompatLLM("local", s.local_llm_model, s.local_llm_url,
                               timeout=s.local_llm_timeout_s)
    prov, model = key.split(":", 1)
    if prov == "groq":
        return OpenAICompatLLM("groq", model, "https://api.groq.com/openai/v1",
                               s.groq_api_key.get_secret_value(), supports_reasoning_effort=True,
                               timeout=s.llm_timeout_s)
    raise KeyError(key)


def cost_of(key: str, u: Usage) -> float:
    p = get_settings().prices.get(key)
    if not p:
        return 0.0  # local models: no API charge (compute tracked separately)
    # shortcut: cached input tokens billed at full price until Groq's cache discount is verified
    return (u.input_tokens * p["in_per_m"] + u.output_tokens * p["out_per_m"]) / 1e6


async def spent(user_id, since: datetime) -> float:
    async with SessionLocal() as db:
        v = await db.scalar(select(func.coalesce(func.sum(ApiUsageRecord.cost_usd), 0))
                            .where(ApiUsageRecord.user_id == user_id,
                                   ApiUsageRecord.created_at >= since))
    return float(v)


async def check_budget(user: User) -> dict:
    now = datetime.now(UTC)
    day = await spent(user.id, now.replace(hour=0, minute=0, second=0, microsecond=0))
    month = await spent(user.id, now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
    status = {"day_usd": day, "month_usd": month, "daily_budget": float(user.daily_budget_usd),
              "monthly_budget": float(user.monthly_budget_usd)}
    if day >= float(user.daily_budget_usd) or month >= float(user.monthly_budget_usd):
        raise BudgetExceeded(f"budget reached: {status}")
    status["alert"] = day >= 0.8 * float(user.daily_budget_usd) or \
        month >= 0.8 * float(user.monthly_budget_usd)
    return status


async def rate_limit(user_id) -> None:
    r = get_redis()
    k = f"llm_rl:{user_id}:{int(time.time() // 60)}"
    n = await r.incr(k)
    if n == 1:
        await r.expire(k, 70)
    if n > get_settings().llm_requests_per_min:
        raise RateLimited("LLM request rate limit reached")


_inflight: dict[str, asyncio.Future] = {}


async def generate(user: User, messages: list[dict], question: str, mode: str = "standard",
                   session_id=None, use_cache: bool = True,
                   route_override: Route | None = None) -> AsyncIterator[str | Done]:
    """Yields text deltas, then one Done. `messages` must already contain system prompt,
    retrieved context and history; `question` is the user's turn (used for routing/cache)."""
    s = get_settings()
    t0 = time.perf_counter()
    rt = route_override or route(question, mode)
    cacheable = use_cache and not rt.personal
    if cacheable and (hit := await cache.lookup(user.id, mode, question,
                                                s.semantic_cache_threshold)):
        yield hit["answer"]
        yield Done(hit["answer"], "cache", asdict(rt), asdict(Usage()), 0.0,
                   (time.perf_counter() - t0) * 1000, (time.perf_counter() - t0) * 1000,
                   hit["cache"])
        return
    await check_budget(user)
    await rate_limit(user.id)

    dedup = hashlib.sha256(f"{user.id}|{mode}|{messages}".encode()).hexdigest()
    if dedup in _inflight:  # identical request already running: share its result
        done: Done = await asyncio.shield(_inflight[dedup])
        yield done.text
        yield done
        return
    fut: asyncio.Future = asyncio.get_running_loop().create_future()
    _inflight[dedup] = fut
    try:
        primary = s.llm_complex if rt.tier == "complex" else s.llm_simple
        chain = [primary] + [k for k in s.llm_fallbacks if k != primary]
        attempts = []
        req = LLMRequest(messages, max_tokens=rt.max_tokens, reasoning_effort=rt.reasoning_effort)
        for key in chain:
            try:
                prov = provider_for(key)
            except KeyError:
                continue
            if prov.provider == "groq" and not prov.api_key:
                attempts.append({"model": key, "error": "no api key"})
                continue
            for attempt in range(3):
                usage, parts, ttft = Usage(), [], None
                try:
                    async for delta in prov.stream(req, usage):
                        if ttft is None:
                            ttft = (time.perf_counter() - t0) * 1000
                        parts.append(delta)
                        yield delta
                    text = "".join(parts)
                    cost = cost_of(prov.key, usage)
                    async with SessionLocal() as db:
                        db.add(ApiUsageRecord(user_id=user.id, session_id=session_id, kind="llm",
                                              provider=prov.provider, model_id=prov.model,
                                              input_tokens=usage.input_tokens,
                                              output_tokens=usage.output_tokens,
                                              cached_tokens=usage.cached_tokens, cost_usd=cost))
                        await db.commit()
                    done = Done(text, prov.key, asdict(rt), asdict(usage), cost, ttft,
                                (time.perf_counter() - t0) * 1000, None, attempts)
                    if cacheable and text.strip():
                        await cache.store(user.id, mode, question, text)
                    fut.set_result(done)
                    yield done
                    return
                except LLMError as e:
                    attempts.append({"model": prov.key, "error": str(e)[:200]})
                    if parts:  # already streamed partial text: don't silently restart
                        raise
                    if not e.retryable or attempt == 2:
                        break
                    await sleep_backoff(attempt, e.retry_after)
        raise LLMError(f"all providers failed: {attempts}")
    except BaseException as e:
        if not fut.done():
            fut.set_exception(e)
            fut.exception()  # mark retrieved
        raise
    finally:
        _inflight.pop(dedup, None)


def since_days(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)
