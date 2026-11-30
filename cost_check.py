"""10-run cost check. Runs the same transcript N times and reports cost per run.

    python tools/cost_check.py samples/sample_01_synthetic.txt --tier cheap --runs 10

Cost comes from OpenRouter's own usage report (usage.cost, in USD).
Also compare your cube's "On me" credit before and after, as the brief asks.
"""
import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from coach.core import call_model, check  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("transcript")
ap.add_argument("--tier", default="cheap", help="cheap, strong, or a full OpenRouter model id")
ap.add_argument("--runs", type=int, default=10)
a = ap.parse_args()

text = Path(a.transcript).read_text()
costs, secs, probs = [], [], []
for i in range(a.runs):
    res = call_model(text, a.tier)
    data = check(res["data"], text)
    costs.append(res["cost"] or 0.0)
    secs.append(res["seconds"])
    probs.append(len(data["problems"]))
    print(f"run {i+1:2d}  {res['model']}  ${costs[-1]:.5f}  {res['seconds']}s  flags={probs[-1]}")

print("-" * 50)
print(f"model:          {res['model']}")
print(f"total cost:     ${sum(costs):.5f}")
print(f"cost per run:   ${sum(costs)/len(costs):.5f}")
print(f"avg seconds:    {statistics.mean(secs):.1f}")
print(f"runs w/ flags:  {sum(p > 0 for p in probs)} of {len(probs)}")
