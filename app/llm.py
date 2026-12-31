import json
import os
import requests


def _call_gemini(prompt: str) -> str | None:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not key:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    resp = requests.post(url, json=payload, timeout=25)
    if resp.status_code != 200:
        return None
    data = resp.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        return None


def _call_groq(prompt: str) -> str | None:
    key = os.getenv("GROQ_API_KEY", "").strip()
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    if not key:
        return None
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        },
        timeout=25,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        return None


def generate_summary(question: str, evidence: dict) -> dict:
    prompt = (
        "Summarize these deterministic analytics results into concise JSON with keys "
        "executive_summary, hypotheses, limitations, and recommendations. "
        "Do not invent numbers.\n"
        f"Question: {question}\n"
        f"Evidence: {json.dumps(evidence)}"
    )
    text = _call_gemini(prompt) or _call_groq(prompt)
    if text:
        return {"mode": "llm", "raw_summary": text}

    comp = evidence.get("period_comparison", {})
    segs = evidence.get("segments", [])
    top_seg = segs[0]["segment"] if segs else "none"
    pct = comp.get("pct_change")
    pct_str = f"{pct:.2f}%" if isinstance(pct, (int, float)) else "N/A"
    return {
        "mode": "deterministic_fallback",
        "executive_summary": (
            f"Metric changed by {pct_str} from {comp.get('period_previous')} "
            f"to {comp.get('period_current')}. Largest segment contributor: {top_seg}."
        ),
        "hypotheses": ["Check segment-level promotions, pricing, or data gaps."],
        "limitations": ["Correlation does not prove causation; LLM unavailable."],
        "recommendations": ["Validate top contributing segment before taking action."],
    }