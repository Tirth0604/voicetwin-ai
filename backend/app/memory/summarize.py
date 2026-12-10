"""Context compression: when the verbatim history grows, fold older turns into a short
summary with the cheapest model."""
from app.llm import gateway
from app.llm.routing.router import Route

SUMMARIZE_AFTER = 10  # turns


async def summarize(user, previous: str | None, turns: list[dict]) -> str:
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in turns)
    msgs = [{"role": "system", "content": "Summarize this conversation in at most 80 words. Keep "
             "names, facts stated, questions asked and commitments. Plain text."},
            {"role": "user", "content": f"Previous summary: {previous or 'none'}\n\n{transcript}"}]
    text = ""
    async for ev in gateway.generate(user, msgs, "summarize", "short", use_cache=False,
                                     route_override=Route("simple", False, "low", 160)):
        if isinstance(ev, str):
            text += ev
    return text.strip()
