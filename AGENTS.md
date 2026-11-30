# Project Instructions for AI Assistant (Daily Brew Assignment)

## Overview
We are building the take-home assignment for **Daily Brew** (a D2C coffee brand):
- **Part B (Mandatory):** Optimize the `Brew Buddy` customer support chatbot to drastically reduce token usage and latency while maintaining answer quality, measured against `brew-buddy/baseline.py`.
- **Part C (Internal Tool):** Build a support tool for "Where is my order?" queries using `orders.csv` (1,000 rows) and `tickets.csv`.

## Strict Rules & Conventions
1. **Never delete or break `brew-buddy/baseline.py`**: Keep it intact so we can run fair side-by-side comparisons against `brew-buddy/optimized.py`.
2. **Use the exact same LLM model** in both `baseline.py` and `optimized.py` so token and cost reductions come purely from architecture improvements (retrieval, rule-based bypass, caching), not model switching.
3. **Environment Variables**: Never hardcode API keys. Load them via `python-dotenv` from `.env` and keep `.env.example` updated.
4. **Medical & Scope Guardrails**: Brew Buddy must NEVER give medical advice (pregnancy, heart conditions, medications) and must never hallucinate answers outside `/kb`.
5. **Clean Code**: Write modular, well-commented Python code that runs locally in under 5 minutes.
