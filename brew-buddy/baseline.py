# baseline.py: the naive version. Sends the WHOLE knowledge base every time.
import glob, time, json, os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))

GEMINI_MODEL = "gemini-2.5-flash-lite"
GROQ_MODEL = "qwen/qwen3.8-27b"
_client_cache = {}

def load_kb():
    text = ""
    for path in sorted(glob.glob("../kb/*")):
        with open(path, encoding="utf-8") as f:
            text += f.read() + "\n"
    return text

SYSTEM_PROMPT = """You are Brew Buddy, the friendly assistant for Daily Brew coffee.
Answer ONLY using the knowledge base below. If the answer is not in it, say you are not sure and offer to connect the customer to the support team.
Never give medical advice.

KNOWLEDGE BASE:
{kb}"""

def call_llm(system, user):
    """Plug in your provider here (Claude, OpenAI, Gemini, Groq...).
    Must return: (answer_text, input_tokens, output_tokens).
    Most provider responses include token usage; use those numbers."""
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
                if attempt < 3 and ("429" in msg or "503" in msg or "RESOURCE_EXHAUSTED" in msg or "UNAVAILABLE" in msg):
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
    kb = load_kb()
    start = time.time()
    text, tok_in, tok_out = call_llm(SYSTEM_PROMPT.format(kb=kb), question)
    return {
        "question": question,
        "answer": text,
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": round(time.time() - start, 2)
    }

if __name__ == "__main__":
    questions = [q.strip() for q in open("../eval/questions.txt", encoding="utf-8") if q.strip()]
    results = [answer(q) for q in questions]
    with open("results_baseline.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print("done:", len(results), "questions")
