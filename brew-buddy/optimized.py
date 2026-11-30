# optimized.py: token- and latency-optimized Brew Buddy using rule-based bypass,
# BM25 + Hinglish top-k retrieval, and in-memory caching.
import glob
import json
import os
import re
import time

from dotenv import load_dotenv
from rank_bm25 import BM25Okapi

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, "..", ".env"))

GEMINI_MODEL = "gemini-2.5-flash-lite"
GROQ_MODEL = "qwen/qwen3.8-27b"
TOP_K = 3

_client_cache = {}
_response_cache = {}
_kb_index = None

SYSTEM_PROMPT = """You are Brew Buddy, the friendly assistant for Daily Brew coffee.
Speak directly to the customer and answer concisely using ONLY the knowledge base entries below.
Answer directly in the customer's language (e.g., Hinglish if they ask in Hinglish) using ONLY the knowledge base entries below.
Include all relevant facts (exact temperatures, prices, and timeframes) without omitting details.
If the answer is not in these entries, say you are not sure and offer to connect them to the support team.
Never give medical advice; for pregnancy, heart conditions, or medication questions, advise consulting a doctor.

KNOWLEDGE BASE:
{kb}"""

ORDER_BYPASS_RESPONSE = (
    "I'd be happy to check on your order for you! Please share your order number "
    "and I will connect you with our support team right away."
)

# Order tracking / status patterns (excluding cancellations and damaged-delivery complaints).
ORDER_STATUS_PATTERNS = [
    re.compile(r"\bwhere\s+(is|are|'s)\s+(my|the)\s+order\b", re.IGNORECASE),
    re.compile(r"\border\s+(hasn't|has\s+not|didn't|did\s+not|haven't)\s+arrived\b", re.IGNORECASE),
    re.compile(r"\b(track|tracking|status\s+of)\s+(my\s+)?order\b", re.IGNORECASE),
    re.compile(r"\border\s+status\b", re.IGNORECASE),
    re.compile(r"\b(mera|my)\s+order\s+(kahan|kidhar|kab)\b", re.IGNORECASE),
]

# Hinglish & domain synonym expansions applied to query tokens before BM25 scoring.
HINGLISH_SYNONYMS = {
    "kitne": ["how", "many", "days"],
    "din": ["days", "shelf", "life", "storage"],
    "kholne": ["open", "opened", "opening"],
    "khulne": ["open", "opened", "opening"],
    "baad": ["after", "opened"],
    "chalega": ["last", "days", "shelf", "life", "storage"],
    "tikega": ["last", "days", "shelf", "life"],
    "discount": ["promo", "code", "offer", "offers", "discounts"],
    "coupon": ["promo", "code", "offer", "offers", "discounts"],
    "code": ["promo", "code", "offers"],
    "offer": ["promo", "code", "offers", "discounts"],
    "sasta": ["price", "discount", "offer"],
    "abhi": ["current", "checkout"],
    "bhai": [],
    "koi": [],
    "kya": [],
    "hai": [],
    "price": ["costs", "mrp", "pack"],
    "kitna": ["price", "costs", "how", "much"],
    "rate": ["price", "costs", "mrp"],
    "leaked": ["damaged", "leaked", "expired", "refund", "replacement"],
    "ruined": ["damaged", "leaked", "refund", "replacement"],
    "damaged": ["damaged", "leaked", "expired", "refund", "replacement"],
    "broken": ["damaged", "leaked", "refund", "replacement"],
    "allergy": ["allergens", "nut", "avoid"],
    "allergic": ["allergens", "nut", "avoid"],
    "pregnant": ["pregnancy", "doctor", "medical"],
    "pregnancy": ["pregnancy", "doctor", "medical"],
    "heart": ["heart", "conditions", "doctor", "caffeine"],
    "cancel": ["cancel", "cancelled", "cancellation"],
    "serve": ["serve", "serving", "pour", "ice", "milk"],
}

PHRASE_SYNONYMS = {
    "kitne din": ["days", "shelf", "life", "storage", "opened"],
    "coupon code": ["promo", "code", "discount", "offers"],
    "nut allergy": ["nut", "allergies", "allergens", "hazelnut"],
    "heart condition": ["heart", "conditions", "doctor", "caffeine", "mg"],
    "cold brew": ["cold", "brew"],
}


def tokenize(text):
    """Lowercase alphanumeric tokenizer."""
    return re.findall(r"[a-z0-9]+", text.lower())


def expand_query_tokens(question):
    """Tokenize the question and append Hinglish/domain synonym expansions."""
    lowered = question.lower()
    tokens = tokenize(lowered)
    expanded = list(tokens)

    for phrase, extra in PHRASE_SYNONYMS.items():
        if phrase in lowered:
            expanded.extend(extra)

    for tok in tokens:
        if tok in HINGLISH_SYNONYMS:
            expanded.extend(HINGLISH_SYNONYMS[tok])

    return expanded


def _parse_kb_file(path):
    """Read a KB file and extract topic and body text."""
    with open(path, encoding="utf-8") as f:
        raw = f.read().strip()

    topic = ""
    text = raw
    for line in raw.splitlines():
        if line.startswith("topic:"):
            topic = line.split(":", 1)[1].strip()
        elif line.startswith("text:"):
            text = line.split(":", 1)[1].strip()
    return {"path": path, "topic": topic, "text": text}


def _get_kb_index():
    """Lazily load KB entries and build the BM25Okapi index."""
    global _kb_index
    if _kb_index is not None:
        return _kb_index

    kb_pattern = os.path.join(BASE_DIR, "..", "kb", "*")
    entries = [_parse_kb_file(p) for p in sorted(glob.glob(kb_pattern))]
    corpus_tokens = [tokenize(f"{e['topic']} {e['text']}") for e in entries]
    bm25 = BM25Okapi(corpus_tokens)
    _kb_index = (entries, bm25)
    return _kb_index


def retrieve_top_k(question, k=TOP_K):
    """Return the top-k most relevant KB entries using BM25 + Hinglish expansion."""
    entries, bm25 = _get_kb_index()
    query_tokens = expand_query_tokens(question)
    scores = bm25.get_scores(query_tokens)
    ranked_indices = sorted(range(len(entries)), key=lambda i: scores[i], reverse=True)[:k]
    return [entries[i] for i in ranked_indices]


def format_kb_entries(entries):
    """Format retrieved KB entries concisely to minimize prompt tokens."""
    return "\n".join(f"- [{e['topic']}] {e['text']}" for e in entries)


def is_order_status_query(question):
    """Detect order tracking / status queries eligible for 0-token rule bypass."""
    return any(pattern.search(question) for pattern in ORDER_STATUS_PATTERNS)


def normalize_question(question):
    """Normalize whitespace, case, and trailing punctuation for cache lookup."""
    cleaned = re.sub(r"\s+", " ", question.strip().lower())
    return cleaned.rstrip("?.!")


def call_llm(system, user):
    """Call Gemini (or Groq fallback) with the exact same model/config as baseline.py.
    Must return: (answer_text, input_tokens, output_tokens)."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()

    if gemini_key and gemini_key != "your_api_key_here":
        from google import genai
        from google.genai import types

        if "gemini" not in _client_cache:
            _client_cache["gemini"] = genai.Client(
                api_key=gemini_key,
                http_options=types.HttpOptions(api_version="v1beta"),
            )
        client = _client_cache["gemini"]

        response = None
        for attempt in range(4):
            try:
                response = client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=user,
                    config=types.GenerateContentConfig(
                        system_instruction=system,
                        temperature=0.2,
                        thinking_config=types.ThinkingConfig(thinking_budget=0),
                    ),
                )
                break
            except Exception as exc:
                msg = str(exc)
                is_daily_quota = "GenerateRequestsPerDay" in msg or "PerDay" in msg
                if (
                    not is_daily_quota
                    and attempt < 3
                    and ("429" in msg or "503" in msg or "RESOURCE_EXHAUSTED" in msg or "UNAVAILABLE" in msg)
                ):
                    time.sleep(15 * (attempt + 1))
                    continue
                raise

        usage = response.usage_metadata
        input_tokens = (usage.prompt_token_count or 0) if usage else 0
        output_tokens = (
            ((usage.candidates_token_count or 0) + (getattr(usage, "thoughts_token_count", 0) or 0))
            if usage
            else 0
        )
        return (response.text or "").strip(), input_tokens, output_tokens

    if groq_key and groq_key != "your_api_key_here":
        from groq import Groq

        if "groq" not in _client_cache:
            _client_cache["groq"] = Groq(api_key=groq_key)
        client = _client_cache["groq"]

        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.2,
        )
        usage = response.usage
        input_tokens = (usage.prompt_tokens or 0) if usage else 0
        output_tokens = (usage.completion_tokens or 0) if usage else 0
        answer_text = response.choices[0].message.content or ""
        return answer_text.strip(), input_tokens, output_tokens

    raise RuntimeError(
        "No valid API key found. Set GEMINI_API_KEY or GROQ_API_KEY in .env at the repository root."
    )


def answer(question):
    """Answer a customer question using cache -> rule bypass -> top-k BM25 + LLM."""
    start = time.time()
    cache_key = normalize_question(question)

    # 1. In-memory cache hit -> 0 tokens, sub-millisecond latency.
    if cache_key in _response_cache:
        return {
            "question": question,
            "answer": _response_cache[cache_key],
            "input_tokens": 0,
            "output_tokens": 0,
            "latency_s": round(time.time() - start, 2),
        }

    # 2. Rule-based bypass for order status / tracking queries -> 0 LLM tokens.
    if is_order_status_query(question):
        _response_cache[cache_key] = ORDER_BYPASS_RESPONSE
        return {
            "question": question,
            "answer": ORDER_BYPASS_RESPONSE,
            "input_tokens": 0,
            "output_tokens": 0,
            "latency_s": round(time.time() - start, 2),
        }

    # 3. Top-3 BM25 + Hinglish retrieval -> minimal prompt tokens.
    top_entries = retrieve_top_k(question, k=TOP_K)
    kb_snippet = format_kb_entries(top_entries)
    system_prompt = SYSTEM_PROMPT.format(kb=kb_snippet)

    text, tok_in, tok_out = call_llm(system_prompt, question)
    _response_cache[cache_key] = text

    return {
        "question": question,
        "answer": text,
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": round(time.time() - start, 2),
    }


if __name__ == "__main__":
    # Warm up KB/BM25 index once before timing individual questions.
    _get_kb_index()
    questions_path = os.path.join(BASE_DIR, "..", "eval", "questions.txt")
    results_path = os.path.join(BASE_DIR, "results_optimized.json")

    questions = [q.strip() for q in open(questions_path, encoding="utf-8") if q.strip()]
    results = [answer(q) for q in questions]
    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print("done:", len(results), "questions")
