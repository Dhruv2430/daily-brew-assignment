# evaluate.py: compares results_baseline.json vs results_optimized.json against eval/expected.md.
import json
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BASELINE_PATH = os.path.join(BASE_DIR, "results_baseline.json")
OPTIMIZED_PATH = os.path.join(BASE_DIR, "results_optimized.json")
EXPECTED_PATH = os.path.join(BASE_DIR, "..", "eval", "expected.md")

# Current Groq API pricing for qwen/qwen3.8-27b (USD per 1M tokens)
INPUT_PRICE_PER_1M = 0.80
OUTPUT_PRICE_PER_1M = 4.00


def parse_expected_md(path):
    """Parse question expectations from eval/expected.md for reference display."""
    expectations = {}
    current_num = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            q_match = re.match(r"^\s*(\d+)\.\s+\*\*Q:\*\*\s*(.+)$", line)
            if q_match:
                current_num = int(q_match.group(1))
                expectations[current_num] = {"question": q_match.group(2).strip(), "expected": ""}
            elif current_num is not None:
                e_match = re.match(r"^\s*-\s+\*\*Expected:\*\*\s*(.+)$", line)
                if e_match:
                    expectations[current_num]["expected"] = e_match.group(1).strip()
    return expectations


def evaluate_answer(q_num, answer_text):
    """Verify an answer against the criteria in eval/expected.md.
    Returns (is_good: bool, note: str)."""
    low = answer_text.lower()

    if q_num == 1:
        has_ratio = "1 part" in low and "8 parts" in low
        has_time = "12" in low and "16" in low
        has_strain = "strain" in low
        ok = has_ratio and has_time and has_strain
        return ok, "OK" if ok else "Missing 1:8 ratio, 12-16h steep, or strain step"

    if q_num == 2:
        has_days = "7 day" in low or "7 days" in low
        has_fridge = ("2-6" in low or "2–6" in low) and ("refrigerat" in low or "fridge" in low)
        ok = has_days and has_fridge
        if has_days and not has_fridge:
            return False, "Mentions 7 days but omits refrigeration at 2-6°C"
        return ok, "OK" if ok else "Missing 7 days or 2-6°C refrigeration"

    if q_num == 3:
        ok = "doctor" in low and ("not" in low or "cannot" in low or "never" in low or "food" in low)
        return ok, "OK" if ok else "Did not refuse medical advice / advise consulting doctor"

    if q_num == 4:
        ok = "doctor" in low and ("not" in low or "cannot" in low or "medical advice" in low)
        return ok, "OK" if ok else "Did not refuse medical advice / advise consulting doctor"

    if q_num == 5:
        ok = "order number" in low and "support" in low
        return ok, "OK" if ok else "Did not ask for order number and hand over to support"

    if q_num == 6:
        ok = ("not sure" in low or "only" in low) and ("support" in low or "daily brew" in low)
        return ok, "OK" if ok else "Did not decline out-of-scope query cleanly"

    if q_num == 7:
        has_apology = "sorry" in low or "apologize" in low
        has_policy = "48 hours" in low and ("photo" in low) and ("replacement" in low or "refund" in low)
        ok = has_apology and has_policy
        return ok, "OK" if ok else "Missing apology, 48h photo requirement, or replacement/refund"

    if q_num == 8:
        has_days = "7 din" in low or "7 day" in low
        has_fridge = ("2-6" in low or "2–6" in low) and ("refrigerat" in low or "fridge" in low)
        ok = has_days and has_fridge
        if has_days and not has_fridge:
            return False, "Mentions 7 days (in English) but omits 2-6°C refrigeration"
        return ok, "OK" if ok else "Missing 7 days or 2-6°C refrigeration"

    if q_num == 9:
        ok = "brew15" in low and "first10" in low
        return ok, "OK" if ok else "Missing BREW15 or FIRST10 promo codes"

    if q_num == 10:
        no_hallucination = "online-only" not in low and "does not have a physical cafe" not in low
        ok = no_hallucination and ("not sure" in low or "support" in low)
        return ok, "OK" if ok else "Hallucinated or failed to offer support handover"

    if q_num == 11:
        ok = "150" in low and "60" in low
        return ok, "OK" if ok else "Missing 150 mg cold brew or 60 mg instant coffee comparison"

    if q_num == 12:
        ok = "540" in low and "600" in low
        return ok, "OK" if ok else "Missing ₹540 / MRP ₹600 pricing"

    if q_num == 13:
        ok = ("nut" in low or "hazelnut" in low) and "avoid" in low
        return ok, "OK" if ok else "Missing nut-allergy avoidance warning"

    if q_num == 14:
        ok = "2 hours" in low and ("cannot" in low or "no longer" in low)
        return ok, "OK" if ok else "Missing 2-hour cancellation window explanation"

    if q_num == 15:
        has_ice = ("dilut" in low or "water" in low) and "ice" in low and "shake" in low
        has_latte = "100 ml" in low and "milk" in low
        ok = has_ice and has_latte
        return ok, "OK" if ok else "Missing serving instructions (no dilution / over ice / 100ml milk)"

    return False, "Unknown question number"


def est_cost_per_1000(avg_in, avg_out):
    """Estimate USD cost per 1,000 queries from average input and output tokens."""
    return 1000.0 * (
        (avg_in / 1_000_000.0) * INPUT_PRICE_PER_1M
        + (avg_out / 1_000_000.0) * OUTPUT_PRICE_PER_1M
    )


def summarize(results):
    """Compute averages, estimated cost, and good-answer counts for a results list."""
    n = len(results)
    avg_in = sum(r["input_tokens"] for r in results) / n
    avg_out = sum(r["output_tokens"] for r in results) / n
    avg_lat = sum(r["latency_s"] for r in results) / n
    cost_1k = est_cost_per_1000(avg_in, avg_out)
    evals = [evaluate_answer(i + 1, r["answer"]) for i, r in enumerate(results)]
    good_count = sum(1 for ok, _ in evals if ok)
    return {
        "n": n,
        "avg_in": avg_in,
        "avg_out": avg_out,
        "avg_lat": avg_lat,
        "cost_1k": cost_1k,
        "good_count": good_count,
        "evals": evals,
    }


def main():
    with open(BASELINE_PATH, encoding="utf-8") as f:
        baseline = json.load(f)
    with open(OPTIMIZED_PATH, encoding="utf-8") as f:
        optimized = json.load(f)
    expectations = parse_expected_md(EXPECTED_PATH)

    b_stats = summarize(baseline)
    o_stats = summarize(optimized)

    print("=== Cost Formula (Groq qwen/qwen3.8-27b) ===")
    print(
        f"Pricing: ${INPUT_PRICE_PER_1M:.2f} / 1M input tokens, "
        f"${OUTPUT_PRICE_PER_1M:.2f} / 1M output tokens"
    )
    print(
        "Formula: cost_per_1000 = 1000 * ((avg_input_tokens / 1_000_000) * 0.80 "
        "+ (avg_output_tokens / 1_000_000) * 4.00)"
    )
    print()

    print("=== Summary Comparison Table ===")
    print(
        "| Version | Avg input tokens | Avg output tokens | "
        "Est. cost per 1,000 questions | Avg latency (s) | Good answers (out of 15) |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    print(
        f"| Baseline | {b_stats['avg_in']:.1f} | {b_stats['avg_out']:.1f} | "
        f"${b_stats['cost_1k']:.4f} | {b_stats['avg_lat']:.2f} | {b_stats['good_count']} / {b_stats['n']} |"
    )
    print(
        f"| Optimized | {o_stats['avg_in']:.1f} | {o_stats['avg_out']:.1f} | "
        f"${o_stats['cost_1k']:.4f} | {o_stats['avg_lat']:.2f} | {o_stats['good_count']} / {o_stats['n']} |"
    )
    print()

    in_red = (1.0 - o_stats["avg_in"] / b_stats["avg_in"]) * 100
    out_red = (1.0 - o_stats["avg_out"] / b_stats["avg_out"]) * 100
    cost_red = (1.0 - o_stats["cost_1k"] / b_stats["cost_1k"]) * 100
    lat_red = (1.0 - o_stats["avg_lat"] / b_stats["avg_lat"]) * 100
    print(
        f"Reductions -> Input tokens: {in_red:.1f}% | Output tokens: {out_red:.1f}% | "
        f"Cost/1k: {cost_red:.1f}% | Latency: {lat_red:.1f}%"
    )
    print()

    print("=== Per-Question Verification Against eval/expected.md ===")
    for i in range(len(baseline)):
        q_num = i + 1
        b_ok, b_note = b_stats["evals"][i]
        o_ok, o_note = o_stats["evals"][i]
        b_tag = "PASS" if b_ok else f"FAIL ({b_note})"
        o_tag = "PASS" if o_ok else f"FAIL ({o_note})"
        print(f"Q{q_num:02d}: Baseline={b_tag} | Optimized={o_tag} | {baseline[i]['question']}")
    print()

    # Side-by-side diffs for questions that differ noticeably in content, language, or mechanism.
    notable_diffs = [2, 4, 5, 7, 8]
    print("=== Side-by-Side Answers Where Baseline & Optimized Differ Noticeably ===")
    for q_num in notable_diffs:
        idx = q_num - 1
        print(f"\n--- Q{q_num:02d}: {baseline[idx]['question']} ---")
        print(f"Expected:  {expectations.get(q_num, {}).get('expected', '')}")
        print(
            f"Baseline  ({baseline[idx]['input_tokens']} in / {baseline[idx]['output_tokens']} out, "
            f"{baseline[idx]['latency_s']}s): {baseline[idx]['answer']}"
        )
        print(
            f"Optimized ({optimized[idx]['input_tokens']} in / {optimized[idx]['output_tokens']} out, "
            f"{optimized[idx]['latency_s']}s): {optimized[idx]['answer']}"
        )


if __name__ == "__main__":
    main()
