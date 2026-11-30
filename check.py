"""Checks the guardrail code itself (no API calls, free).   python tools/check.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from coach.core import check, parse_json, quote_found  # noqa: E402

T = (Path(__file__).resolve().parent.parent / "samples" / "sample_01_synthetic.txt").read_text()
ok = True


def expect(name, got, want):
    global ok
    print(("PASS " if got == want else "FAIL ") + name)
    ok &= got == want


expect("exact quote is found",
       quote_found("I think I could prep something on Sunday for those two nights", T), True)
expect("quote with speaker label + different punctuation is found",
       quote_found("Coach: I'll send you that list of easy high-protein dinners I mentioned", T), True)
expect("made-up quote is rejected",
       quote_found("I promise to run a half marathon next month with my sister", T), False)
expect("too-short quote is rejected", quote_found("Sunday prep", T), False)

d = check({"recap": {"next_steps": [{"text": "Prep dinners by Dec 3", "quote": "prep something on Sunday for those two nights"}]},
           "coach_checklist": []}, T)
expect("invented date is flagged", any("Dec 3" in f for f in d["recap"]["next_steps"][0]["flags"]), True)

d = check({"recap": {"wins": [], "challenges": ["Your knee is still sore going down stairs"], "next_steps": []},
           "coach_checklist": [], "private_notes_for_coach": ["Knee still sore going down stairs"]}, T)
expect("private note leaking into recap is caught", len(d["leaks"]), 1)
expect("empty next steps is a problem", any("No next steps" in p for p in d["problems"]), True)

expect("JSON inside ``` fences parses", parse_json('```json\n{"a": 1}\n```'), {"a": 1})

print("\nALL PASS" if ok else "\nSOME CHECKS FAILED")
sys.exit(0 if ok else 1)
