"""10-run cost check. Drafts the same show N times and reports cost per run.

    python cost_check.py sample_collection.json --tier cheap --runs 10

Spends real OpenRouter credit (unless MOCK=1). Cost comes from OpenRouter's own usage
report (usage.cost, in USD). Also compare your "On me" credit before and after.
The sample has no photos, so real shows with photos cost more: run it on a test show too.
"""
import argparse
import copy
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import call_model  # noqa: E402
from guardrails import check  # noqa: E402
from privacy import clean_show  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("show", help="a show JSON file, like sample_collection.json")
ap.add_argument("--tier", default="cheap", help="cheap, strong, or a full OpenRouter model id")
ap.add_argument("--runs", type=int, default=10)
a = ap.parse_args()

show = clean_show(json.loads(Path(a.show).read_text(encoding="utf-8")))
costs, secs, flags = [], [], []
for i in range(a.runs):
    res = call_model(copy.deepcopy(show), a.tier)
    data = check(res["data"], show)
    costs.append(res["cost"] or 0.0)
    secs.append(res["seconds"])
    flags.append(len(data["problems"]))
    print(f"run {i+1:2d}  {res['model']}  ${costs[-1]:.5f}  {res['seconds']}s  flags={flags[-1]}")

print("-" * 50)
print(f"model:          {res['model']}")
print(f"works per show: {len(show.get('works') or [])}")
print(f"total cost:     ${sum(costs):.5f}")
print(f"cost per show:  ${sum(costs)/len(costs):.5f}")
print(f"avg seconds:    {statistics.mean(secs):.1f}")
print(f"runs w/ flags:  {sum(f > 0 for f in flags)} of {len(flags)}")
