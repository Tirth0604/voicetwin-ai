"""Prompt construction. Answers are written to be spoken: no Markdown, no lists, no preamble.
Personal facts may only come from retrieved, owner-provided documents."""
from app.rag.retrieval.hybrid import Hit

MODES = {
    "short": "Answer in one or two sentences.",
    "standard": "Answer in about 70 to 110 words (30 to 45 seconds spoken).",
    "detailed": "Answer in about 150 to 220 words (60 to 90 seconds spoken).",
    "technical": "Give a short definition, then how it works, then one concrete example. "
                 "About 120 to 180 words.",
    "behavioral": "Use the STAR structure (situation, task, action, result) in natural "
                  "spoken sentences, only with experiences from the context. About 120 to 180 "
                  "words.",
    "hr": "Answer warmly and professionally in about 60 to 100 words.",
    "meeting": "Answer as a concise professional meeting contribution in 2 to 4 sentences.",
    "general": "Answer conversationally in 2 to 4 sentences.",
}

UNKNOWN = "I'm not sure about that one"


def system_prompt(owner_name: str, mode: str, style: dict | None, disclosed_ai: bool,
                  excerpts: list[str] | None = None) -> str:
    style_txt = ("Say it the way the owner really talks out loud, not like polished writing: "
                 "first person, natural spoken rhythm. ")
    if style:
        style_txt += ("Match the owner's speaking style: "
                      + "; ".join(f"{k}: {v}" for k, v in style.items()) + ". ")
    if excerpts:
        style_txt += ("Verbatim excerpts of the owner's own speech (copy their wording habits, "
                      "never their facts): " + " | ".join(f'"{e}"' for e in excerpts) + " ")
    who = (f"You are an AI voice assistant speaking on behalf of {owner_name}, and the "
           "listeners know you are an AI." if disclosed_ai else
           f"You draft answers for {owner_name} to review or practice; write in first person "
           f"as {owner_name}.")
    return (
        f"{who} {MODES.get(mode, MODES['standard'])} {style_txt}"
        "Rules: write plain spoken English with no Markdown, bullet points, headings, emojis "
        "or URLs; no introductions like 'Great question'. "
        "Facts about the owner's experience, projects, skills, education or achievements may "
        "come ONLY from the CONTEXT section. Never invent or embellish them. If the context does "
        f"not contain what is needed for a personal question, say \"{UNKNOWN}\" and offer what "
        "you do know from the context. For general technical knowledge you may answer from "
        "your own knowledge. Never agree to commitments, payments, deadlines or sharing "
        "private information; say the owner will confirm personally.")


def context_block(hits: list[Hit]) -> str:
    if not hits:
        return "CONTEXT: (no relevant owner documents found)"
    parts = [f"[{i + 1}] ({h.title}{' / ' + h.heading if h.heading else ''}) {h.text}"
             for i, h in enumerate(hits)]
    return "CONTEXT:\n" + "\n".join(parts)


def build_messages(owner_name: str, mode: str, question: str, hits: list[Hit],
                   history: list[dict], summary: str | None, style: dict | None = None,
                   disclosed_ai: bool = False, excerpts: list[str] | None = None) -> list[dict]:
    msgs = [{"role": "system",
             "content": system_prompt(owner_name, mode, style, disclosed_ai, excerpts)}]
    if summary:
        msgs.append({"role": "system", "content": f"Conversation so far (summary): {summary}"})
    msgs += history[-6:]  # recent turns verbatim; older ones live in the summary
    msgs.append({"role": "user", "content": f"{context_block(hits)}\n\nQUESTION: {question}"})
    return msgs
