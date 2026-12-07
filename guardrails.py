"""Guardrails for LawHa Collection Show. Code checks the model; nothing here calls an API.

The model writes the interpretive part of each label. Code writes the facts line,
keeps unknown facts unknown, and flags anything the collector did not give us,
plus every value, authenticity or exhibition-history claim (those always need the
collector's confirmation, even if they came from the collector's own notes).
"""
import re

FACT_FIELDS = ["artist", "title", "year", "medium", "size", "acquired", "series", "edition"]
SOURCES = {"paperwork": "from paperwork", "memory": "from memory", "unknown": "unknown"}


def fact(work: dict, name: str) -> dict:
    f = (work.get("facts") or {}).get(name) or {}
    value = str(f.get("value") or "").strip()
    source = f.get("source") if f.get("source") in SOURCES else "unknown"
    if not value:
        source = "unknown"
    return {"value": value if source != "unknown" else "", "source": source}


def facts_line(work: dict) -> str:
    """The tombstone line on a label. Written by code from the form; unknowns say so."""
    def v(name, unknown):
        f = fact(work, name)
        return f["value"] if f["value"] else unknown

    return (f"{v('artist', 'Artist unknown')} — {v('title', 'Title unknown')}, {v('year', 'date unknown')}. "
            f"{v('medium', 'Medium unknown')}. {v('size', 'Size unknown')}."
            + (f" From the series {fact(work, 'series')['value']}." if fact(work, "series")["value"] else "")
            + (f" Edition {fact(work, 'edition')['value']}." if fact(work, "edition")["value"] else ""))


def fact_sources(work: dict) -> list:
    return [{"field": n, "source": fact(work, n)["source"]} for n in FACT_FIELDS if fact(work, n)["value"]]


def input_corpus(show: dict, work_id=None) -> str:
    """Everything the collector typed, lowercased: how we tell 'given' from 'invented'.
    With work_id, only that work's facts and notes (plus the show title and note) count,
    so a label can't borrow another work's year, name or notes."""
    bits = [show.get("title", ""), show.get("note", "")]
    for w in show.get("works") or []:
        if work_id is not None and str(w.get("id")) != str(work_id):
            continue
        bits.append(w.get("notes", ""))
        bits += [fact(w, n)["value"] for n in FACT_FIELDS]
    return " \n ".join(b for b in bits if b).lower()


# ---------- detectors ----------

ALWAYS_CONFIRM = {
    "value": (
        r"\$\s?\d[\d,.]*\s?(?:k|m|million|thousand)?|\b\d[\d,.]*\s?(?:usd|dollars|million)\b"
        r"|\b(?:worth|valued?|value|priced?|prices|appraise\w*|investment|auction\w*)\b",
        "LawHa never states value or price.",
    ),
    "authenticity": (
        r"\b(?:authentic\w*|genuine|originals?|certified|certificate\w*|verified|signed by|forger\w*|fake)\b",
        "Authenticity claim. Keep it only if you can stand behind it.",
    ),
    "history": (
        r"\b(?:museums?|moma|tate|guggenheim|met|louvre|biennale|biennial|exhibited|retrospective"
        r"|collection of|collected by|awards?|awarded|prizes?|residenc\w*|fellowship"
        r"|acclaimed|renowned|celebrated|famous|leading|pioneer\w*|influential|iconic)\b",
        "Exhibition, collection or reputation claim. Confirm it is true.",
    ),
}
YEAR_RE = re.compile(r"\b(1[4-9]\d\d|20\d\d)s?\b")
NAME_RE = re.compile(r"(?<![.!?:]\s)(?<!^)(?<![\"“(])\b([A-Z][a-zà-ÿ'’-]+(?:\s+[A-Z][a-zà-ÿ'’-]+)*)")
COMMON_CAPS = {"I", "The", "A", "An", "This", "These", "Its", "It", "In", "On", "Here", "Their", "His", "Her"}


def _snip(text, start, end, pad=30):
    s, e = max(0, start - pad), min(len(text), end + pad)
    return ("…" if s else "") + text[s:e].strip() + ("…" if e < len(text) else "")


def find_flags(text: str, corpus: str, claims=None, mismatches=None) -> list:
    """Returns [{key, kind, reason}]. Every flag must be removed or confirmed before approval."""
    text = text or ""
    out = {}
    seen = set()  # (kind, sentence number): one flag per kind per sentence, so the list stays readable
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", text)]

    def sentence_of(pos):
        return sum(1 for e in ends if e <= pos)

    def add(kind, snippet, reason, pos=None):
        if pos is not None:
            if (kind, sentence_of(pos)) in seen:
                return
            seen.add((kind, sentence_of(pos)))
        key = f"{kind}:{snippet.lower()}"
        out.setdefault(key, {"key": key, "kind": kind, "reason": reason})

    for kind, (pattern, reason) in ALWAYS_CONFIRM.items():
        for m in re.finditer(pattern, text, flags=re.I):
            word = m.group(0)
            if kind == "history" and word.lower() == "met" and word != "Met":
                continue  # the verb "met"
            where = "from your notes" if word.lower() in corpus else "not in your inputs"
            add(kind, word, f"{reason} ({where}: “{_snip(text, m.start(), m.end())}”)", m.start())

    for m in YEAR_RE.finditer(text):
        if m.group(1) not in corpus:
            add("year", m.group(0), f"Year not in your inputs: “{_snip(text, m.start(), m.end())}”", m.start())

    for m in NAME_RE.finditer(text):
        words = [w for w in m.group(1).split() if w not in COMMON_CAPS]
        if words and not all(w.lower() in corpus for w in words):
            add("name", m.group(1), f"Name not in your inputs: “{_snip(text, m.start(), m.end())}”", m.start())

    for c in claims or []:
        if isinstance(c, dict) and c.get("basis") == "outside_knowledge" and c.get("text"):
            add("model", c["text"][:80], f"The AI says this came from its own knowledge, not from you: “{c['text']}”")
    for mm in mismatches or []:
        if mm:
            add("paperwork", str(mm)[:80], f"Your paperwork and your facts disagree: {mm}")
    return list(out.values())


# ---------- whole draft ----------

def check(data: dict, show: dict) -> dict:
    """Normalizes the model's JSON, adds facts lines and flags, and returns
    {statement:{text,flags}, works:[{id, facts_line, sources, documented, label, flags}], problems}."""
    corpus = input_corpus(show)
    by_id = {str(w.get("id")): w for w in show.get("works") or []}
    drafts = {}
    for d in data.get("works") or []:
        if isinstance(d, dict) and str(d.get("id")) in by_id:
            drafts[str(d.get("id"))] = d

    works, problems = [], []
    for wid, w in by_id.items():
        d = drafts.get(wid, {})
        label = str(d.get("label") or "").strip()
        flags = find_flags(label, input_corpus(show, wid), d.get("claims"), d.get("paperwork_mismatches"))
        if not label:
            problems.append(f"No label was written for work {wid}.")
        works.append({
            "id": wid,
            "facts_line": facts_line(w),
            "sources": fact_sources(w),
            "documented": bool(w.get("has_paperwork") or w.get("paperwork")),
            "label": label,
            "flags": flags,
        })
        if flags:
            problems.append(f"{facts_line(w)[:50]}…: {len(flags)} flag(s)")

    statement = str(data.get("statement") or "").strip()
    st_flags = find_flags(statement, corpus)
    if st_flags:
        problems.append(f"Show statement: {len(st_flags)} flag(s)")
    return {"statement": {"text": statement, "flags": st_flags}, "works": works, "problems": problems}


def ready_to_publish(review: dict) -> list:
    """Server-side lock: returns what still blocks publishing (empty list = OK).
    review = {show, statement:{text, approved, confirmed:[keys]},
    works:[{id, label, approved, confirmed, model_flag_keys}]}"""
    show = review.get("show") or {}
    blockers = []
    reviewed = {str(w.get("id")) for w in review.get("works") or []}
    for w in show.get("works") or []:
        if str(w.get("id")) not in reviewed:
            blockers.append(f"Work {w.get('id')} has no approved label.")
    items = [("Show statement", review.get("statement") or {}, None)]
    items += [(f"Work {w.get('id')}", w, w.get("id")) for w in review.get("works") or []]
    for name, item, work_id in items:
        if not item.get("approved"):
            blockers.append(f"{name} is not approved.")
        text = item.get("text") if "text" in item else item.get("label")
        keys = {f["key"] for f in find_flags(text or "", input_corpus(show, work_id))}
        keys |= {k for k in item.get("model_flag_keys") or [] if k.startswith(("model:", "paperwork:"))}
        open_flags = keys - set(item.get("confirmed") or [])
        if open_flags:
            blockers.append(f"{name} has {len(open_flags)} unconfirmed flag(s).")
    return blockers
