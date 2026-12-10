"""Guided reference scripts covering the speaking styles the spec asks for. Language codes are
BCP-47; hi/gu are collected for analysis even though no local cloning engine supports gu."""
SCRIPTS = [
    {"id": "conv-1", "category": "conversational", "language": "en",
     "text": "Honestly, I wasn't sure it would work at first, but after a couple of tries it "
             "came together pretty nicely."},
    {"id": "prof-1", "category": "professional", "language": "en",
     "text": "Thank you for having me. I'd like to walk you through the results from last "
             "quarter and what we plan to do next."},
    {"id": "tech-1", "category": "technical", "language": "en",
     "text": "A transformer uses self-attention, so every token can look at every other token. "
             "That's why GPUs, CUDA kernels and batching matter so much for latency."},
    {"id": "tech-2", "category": "technical", "language": "en",
     "text": "We store vectors in PostgreSQL with pgvector, then combine BM25 and cosine "
             "similarity using reciprocal rank fusion."},
    {"id": "fast-1", "category": "fast", "language": "en",
     "text": "Read this one quickly: the build passed, the tests are green, and the deploy "
             "finished in under four minutes."},
    {"id": "slow-1", "category": "slow", "language": "en",
     "text": "Now slowly and clearly... Each step matters. Take your time... and pause where it "
             "feels natural."},
    {"id": "q-1", "category": "question", "language": "en",
     "text": "Could you tell me more about how you'd approach this? What would you do first?"},
    {"id": "emo-happy", "category": "emotion", "language": "en",
     "text": "That's fantastic news! I'm really excited we finally got it working."},
    {"id": "emo-serious", "category": "emotion", "language": "en",
     "text": "I understand the concern, and I want to be careful about how we handle this."},
    {"id": "short-1", "category": "short", "language": "en", "text": "Yes, that works for me."},
    {"id": "long-1", "category": "long", "language": "en",
     "text": "When I started the project, the main problem was that every request went to the "
             "most expensive model, so I added a router that sends simple questions to a small "
             "model and only escalates when the answer needs deeper reasoning."},
    {"id": "hi-1", "category": "conversational", "language": "hi",
     "text": "नमस्ते, मेरा नाम ... है। मैं सॉफ़्टवेयर और मशीन लर्निंग पर काम करता हूँ।"},
    {"id": "gu-1", "category": "conversational", "language": "gu",
     "text": "નમસ્તે, હું સોફ્ટવેર અને મશીન લર્નિંગ પર કામ કરું છું."},
]

LEVELS = {
    "quick": {"min_s": 30, "max_s": 60},
    "standard": {"min_s": 300, "max_s": 600},
    "advanced": {"min_s": 1800, "max_s": 3600},
}

CONSENT_STATEMENT_V1 = (
    "I confirm that the voice recordings I provide are of my own voice, that I am at least 18 "
    "years old, and that I consent to VoiceTwin AI analysing them and creating a synthetic voice "
    "model of my voice for my own use. I understand synthetic audio must be disclosed as "
    "AI-generated when used with other people, and that I can delete my voice data at any time."
)

REPRESENTATIVE_STATEMENT_V1 = (
    "I authorize VoiceTwin AI to answer approved questions in conversations using a synthetic "
    "version of my voice. I understand it will always announce that it is an AI, will not make "
    "commitments, payments or share private information on my behalf, and that I can take over "
    "or stop it at any time."
)
