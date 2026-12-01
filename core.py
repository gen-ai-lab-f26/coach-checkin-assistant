"""Core logic: prompt, model call, and the guardrail checks.

The model drafts. Code checks. A person approves.
"""
import json
import os
import re
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def load_env():
    """Read .env into os.environ (no extra dependency needed)."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.split(" #")[0].strip().strip('"').strip("'")  # allow quotes / trailing comments
                os.environ.setdefault(k.strip(), v)


load_env()

# Model ids: check https://openrouter.ai/models and change in .env if needed.
MODELS = {
    "cheap": os.environ.get("MODEL_CHEAP", "openai/gpt-4o-mini"),
    "strong": os.environ.get("MODEL_STRONG", "anthropic/claude-sonnet-4.5"),
}

SYSTEM_PROMPT = """You help a fitness coach turn a client call transcript into two documents.

1. CLIENT RECAP — the client will read this. Warm, short, second person ("you").
   Sections: wins, challenges, next_steps.
   Next steps are ONLY things the client actually agreed to do on the call.
   Never include the coach's private observations, concerns, or business notes.
2. COACH CHECKLIST — only the coach sees this. Things the COACH said they would do,
   or should follow up on (e.g. "send the meal plan", "check in about the injury").

Rules:
- Every next step and every checklist item MUST include "quote": an exact, word-for-word
  excerpt (8-25 words) copied from the transcript that supports it. Copy it exactly.
- If something is unclear, do not guess. Leave it out.
- Do not invent dates, numbers, or commitments that are not in the transcript.

Return ONLY JSON, no markdown, in this shape:
{
  "client_name": "first name or null",
  "recap": {
    "wins": ["..."],
    "challenges": ["..."],
    "next_steps": [{"text": "...", "quote": "..."}]
  },
  "coach_checklist": [{"task": "...", "quote": "..."}],
  "private_notes_for_coach": ["anything sensitive that must NOT go to the client"]
}"""


# ---------- model call ----------

def call_model(transcript: str, tier: str = "cheap") -> dict:
    """Returns {"data": parsed_json, "model": id, "cost": float|None, "seconds": float}."""
    if os.environ.get("MOCK") == "1":
        return _mock(transcript)

    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key or "replace-with" in key:
        raise RuntimeError("No OPENROUTER_API_KEY in .env (or set MOCK=1 to try the UI).")

    model = MODELS.get(tier, tier)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "TRANSCRIPT:\n" + transcript},
        ],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "usage": {"include": True},  # asks OpenRouter to return the $ cost
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    t0 = time.time()
    r = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=120)
    if r.status_code == 400:  # some models reject JSON mode; the prompt already asks for JSON
        payload.pop("response_format")
        r = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=120)
    if not r.ok:
        raise RuntimeError(f"OpenRouter error {r.status_code}: {r.text[:300]}")
    body = r.json()
    if not body.get("choices"):
        raise RuntimeError(f"OpenRouter returned no answer: {str(body)[:300]}")
    text = body["choices"][0]["message"]["content"] or ""
    usage = body.get("usage") or {}
    return {
        "data": parse_json(text),
        "model": body.get("model", model),
        "cost": usage.get("cost"),
        "tokens": usage.get("total_tokens"),
        "seconds": round(time.time() - t0, 1),
    }


def parse_json(text: str) -> dict:
    """Models sometimes wrap JSON in ``` fences or add a sentence. Strip that."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("Model did not return JSON:\n" + text[:300])
    return json.loads(text[start : end + 1])


# ---------- guardrails (code checks the model) ----------

def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"^\s*[a-z ]{1,20}:\s*", "", s)  # drop a leading "Coach:" speaker label
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def quote_found(quote: str, transcript: str) -> bool:
    """True if the quote really appears in the transcript (ignoring case/punctuation).
    Allows the model to drop speaker labels, but not to make words up."""
    q, t = _norm(quote or ""), _norm(transcript)
    if len(q.split()) < 4:
        return False  # too short to prove anything
    if q in t:
        return True
    # tolerate one small slip: 90% of the quote's consecutive 5-word chunks must be present
    words = q.split()
    grams = [" ".join(words[i : i + 5]) for i in range(max(1, len(words) - 4))]
    hits = sum(g in t for g in grams)
    return hits / len(grams) >= 0.9


DATE_RE = re.compile(
    r"\b(mon|tues|wednes|thurs|fri|satur|sun)day\b|\b\d{1,2}/\d{1,2}\b|"
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}\b",
    re.I,
)


def check(data: dict, transcript: str) -> dict:
    """Adds a 'flags' list to every item and returns a summary.
    A flagged item must be fixed or removed by the coach before approval."""
    t_norm = _norm(transcript)
    problems = []

    def flag_item(item, text_key, where):
        flags = []
        if not quote_found(item.get("quote", ""), transcript):
            flags.append("Quote not found in transcript — check this really was said.")
        for m in DATE_RE.finditer(item.get(text_key, "")):
            if _norm(m.group(0)) not in t_norm:
                flags.append(f'Date "{m.group(0)}" is not in the transcript.')
        item["flags"] = flags
        if flags:
            problems.append(f"{where}: {item.get(text_key, '')[:60]}")

    # Models don't always follow the shape exactly. Normalize before checking.
    def as_text(x):
        return x if isinstance(x, str) else str(x.get("text") or x.get("task") or "") if isinstance(x, dict) else str(x)

    def as_items(lst, key):
        out = []
        for x in lst or []:
            if isinstance(x, dict):
                out.append({key: as_text(x), "quote": str(x.get("quote") or "")})
            else:
                out.append({key: str(x), "quote": ""})
        return out

    recap = data.get("recap") if isinstance(data.get("recap"), dict) else {}
    data["recap"] = recap
    for key in ("wins", "challenges"):
        recap[key] = [as_text(x) for x in (recap.get(key) or [])]
    recap["next_steps"] = as_items(recap.get("next_steps"), "text")
    data["coach_checklist"] = as_items(data.get("coach_checklist"), "task")
    data["private_notes_for_coach"] = [as_text(x) for x in (data.get("private_notes_for_coach") or [])]

    for i, step in enumerate(recap["next_steps"]):
        flag_item(step, "text", f"Next step {i+1}")
    for i, task in enumerate(data["coach_checklist"]):
        flag_item(task, "task", f"Checklist {i+1}")

    # Leak check: private notes must not show up in the client recap.
    recap_text = _norm(json.dumps(recap))
    leaks = []
    for note in data["private_notes_for_coach"]:
        words = [w for w in _norm(note).split() if len(w) > 4]
        if words and sum(w in recap_text for w in words) / len(words) > 0.6:
            leaks.append(note)
    data["leaks"] = leaks
    if leaks:
        problems.append(f"{len(leaks)} private note(s) appear in the client recap")

    if not recap["next_steps"]:
        problems.append("No next steps found — was anything agreed on the call?")

    data["problems"] = problems
    return data


def recap_as_text(recap: dict, client_name=None) -> str:
    hi = f"Hi {client_name}," if client_name else "Hi,"
    lines = [hi, "", "Here's a quick recap of our session.", ""]
    for title, key in (("Wins", "wins"), ("Challenges", "challenges")):
        if recap.get(key):
            lines.append(title + ":")
            lines += [f"- {x}" for x in recap[key]]
            lines.append("")
    if recap.get("next_steps"):
        lines.append("Your next steps:")
        lines += [f"- {s['text'] if isinstance(s, dict) else s}" for s in recap["next_steps"]]
    return "\n".join(lines).strip()


# ---------- mock (no API key needed) ----------

def _mock(transcript: str) -> dict:
    """Canned answer so the UI and checks can be tried without spending money.
    One quote is deliberately fake so you can see the guardrail flag it."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", transcript) if len(s.split()) >= 8]
    real = sentences[:3] if sentences else ["(no transcript text)"]
    return {
        "data": {
            "client_name": None,
            "recap": {
                "wins": ["(mock) You kept your routine going this week."],
                "challenges": ["(mock) Evenings are still the hardest time."],
                "next_steps": [
                    {"text": "(mock) Do the thing you agreed to.", "quote": real[0]},
                    {"text": "(mock) Check in by Friday.", "quote": "we will definitely meet again on Friday at noon"},
                ],
            },
            "coach_checklist": [{"task": "(mock) Send the plan you promised.", "quote": real[-1]}],
            "private_notes_for_coach": [],
        },
        "model": "MOCK",
        "cost": 0.0,
        "tokens": 0,
        "seconds": 0.0,
    }
