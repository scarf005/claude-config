"""summary.py OUT: print repeated failures, mean grade, turns and cost per policy version and per case.
Runs that exited non-zero or have no valid grade count only in the `errored` column."""
import collections
import glob
import json
import os
import sys


def load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


rows = []
for run in sorted(glob.glob(os.path.join(sys.argv[1], "runs", "*-*-*"))):
    case, variant, _ = os.path.basename(run).rsplit("-", 2)
    grade = load(os.path.join(run, "grade.json"), {})
    lines = open(os.path.join(run, "out.jsonl")).readlines() if os.path.exists(os.path.join(run, "out.jsonl")) else []
    result = next((json.loads(l) for l in reversed(lines) if '"type":"result"' in l), {})
    ok = load(os.path.join(run, "rc"), 1) == 0 and isinstance(grade.get("task_score"), int)
    rows.append((case, variant, ok, bool(grade.get("repeated_failure")), grade.get("task_score") or 0,
                 result.get("num_turns") or 0, result.get("total_cost_usd") or 0))
by = collections.defaultdict(list)
for case, variant, *rest in rows:
    by[variant].append(rest)
    by[(case, variant)].append(rest)
variants = sorted({r[1] for r in rows})
mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")
print("| policy | runs | errored | repeated failures | mean grade | mean turns | cost (USD) |\n"
      "| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
for v in variants:
    ok = [r for r in by[v] if r[0]]
    print(f"| {v} | {len(by[v])} | {len(by[v]) - len(ok)} | {sum(r[1] for r in ok)} | {mean([r[2] for r in ok]):.2f} "
          f"| {mean([r[3] for r in ok]):.0f} | {sum(r[4] for r in by[v]):.2f} |")
print()
for case in sorted({r[0] for r in rows}):
    print(case, "  ".join(f"{v}: {sum(r[1] for r in by[(case, v)] if r[0])} fails, "
                          f"grade {mean([r[2] for r in by[(case, v)] if r[0]]):.1f}" for v in variants if by[(case, v)]))
